"""HTTP к ЕИС: не чаще 1 запроса в секунду, повтор с нарастающей паузой, прокси из EIS_PROXY.

ЕИС отвечает только на российские IP; с зарубежного адреса или через VPN запросы висят до таймаута.
Сертификат zakupki.gov.ru выдан «Russian Trusted Sub CA» (Минцифры) — его нет в стандартном наборе
корневых сертификатов. Путь к PEM с корневым и промежуточным сертификатом — в EIS_CA_BUNDLE (см. docs/eis.md).
"""
from __future__ import annotations

import os
import random
import re
import ssl
import time
from pathlib import Path
from urllib.parse import unquote

import httpx

BASE = 'https://zakupki.gov.ru'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36'
RETRY_STATUS = {408, 429, 500, 502, 503, 504}


class TooLarge(Exception):
    """Файл больше лимита: не скачиваем (в каталоге — skipped_too_large)."""


class EisClient:
    def __init__(self, delay: float = 1.0, retries: int = 4, timeout: float = 40, proxy: str | None = None,
                 backoff: float = 2.0, max_backoff: float = 120.0, verify: ssl.SSLContext | str | bool | None = None,
                 transport: httpx.BaseTransport | None = None, sleep=time.sleep):
        self.delay, self.retries, self.backoff, self.max_backoff = delay, retries, backoff, max_backoff
        self.sleep = sleep
        self._last = 0.0
        self.requests = 0
        if verify is None:
            verify = os.environ.get('EIS_CA_BUNDLE') or True
        if isinstance(verify, str):  # системные корневые + сертификаты Минцифры из файла
            ctx = ssl.create_default_context()
            ctx.load_verify_locations(cafile=verify)
            verify = ctx
        self.http = httpx.Client(headers={'User-Agent': UA, 'Accept-Language': 'ru-RU,ru;q=0.9'}, timeout=timeout,
                                 follow_redirects=True, proxy=proxy or os.environ.get('EIS_PROXY') or None,
                                 verify=verify, transport=transport)

    def _throttle(self) -> None:
        """Не чаще одного запроса в `delay` секунд, считая и повторы."""
        wait = self.delay - (time.monotonic() - self._last)
        if wait > 0:
            self.sleep(wait)
        self._last = time.monotonic()
        self.requests += 1

    def _pause(self, attempt: int, resp: httpx.Response | None) -> float:
        """Пауза перед повтором: Retry-After от сервера, иначе 2, 4, 8… с (до max_backoff) с небольшим разбросом."""
        ra = resp.headers.get('retry-after', '') if resp is not None else ''
        if ra.strip().isdigit():
            return min(float(ra), self.max_backoff)
        return min(self.backoff * 2 ** attempt, self.max_backoff) * random.uniform(0.9, 1.1)

    def _request(self, url: str, params: dict | None, stream: bool, headers: dict | None = None):
        if url.startswith('/'):
            url = BASE + url
        err: Exception | None = None
        for i in range(self.retries):
            self._throttle()
            resp = None
            try:
                req = self.http.build_request('GET', url, params=params or None, headers=headers)
                resp = self.http.send(req, stream=stream)
                if resp.status_code in RETRY_STATUS:
                    raise httpx.HTTPStatusError(f'HTTP {resp.status_code}', request=req, response=resp)
                if resp.status_code >= 400:  # 403, 404 и т. п. — повтор не поможет
                    resp.close()
                    raise RuntimeError(f'ЕИС ответила HTTP {resp.status_code}: {url}')
                return resp
            except httpx.HTTPError as e:
                err = e
                if resp is not None:
                    resp.close()
                if i + 1 < self.retries:
                    self.sleep(self._pause(i, resp))
        raise RuntimeError(f'ЕИС не ответила после {self.retries} попыток: {url}: {err}')

    def get(self, url: str, **params) -> httpx.Response:
        return self._request(url, params, stream=False)

    def download(self, url: str, dest_dir: Path, fallback_name: str, max_bytes: int | None = None,
                 name_fn=None) -> tuple[Path, int]:
        """Скачать файл потоком во временный `.part` и переименовать, когда он целиком на диске.

        Обрыв связи посреди потока (ZAKUP-88): до `retries` попыток с паузой; если сервер умеет Range (206) —
        докачка с места обрыва, иначе заново. Не докачался — `.part` удаляется, «готового» файла нет:
        закупка остаётся partial и при повторном запуске файл скачается снова.
        `name_fn(name) -> Path` выбирает итоговый путь по имени из Content-Disposition.
        """
        part: Path | None = None
        n = 0
        try:
            for attempt in range(self.retries):
                r = self._request(url, None, stream=True, headers={'Range': f'bytes={n}-'} if n else None)
                try:
                    if part is None:
                        size = int(r.headers.get('content-length') or 0)
                        if max_bytes and size > max_bytes:
                            raise TooLarge(f'{size} байт > лимита {max_bytes}')
                        name = filename_from(r, fallback_name)
                        target = name_fn(name) if name_fn else dest_dir / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        part = target.with_name(target.name + '.part')
                    resume = n and r.status_code == 206 and r.headers.get('content-range', '').startswith(f'bytes {n}-')
                    if not resume:
                        n = 0
                    with open(part, 'ab' if resume else 'wb') as f:
                        for chunk in r.iter_bytes(1 << 16):
                            n += len(chunk)
                            if max_bytes and n > max_bytes:
                                raise TooLarge(f'больше лимита {max_bytes} байт')
                            f.write(chunk)
                    os.replace(part, target)
                    return target, n
                except httpx.TransportError:      # обрыв посреди потока: ReadError, RemoteProtocolError, таймаут
                    if attempt + 1 >= self.retries:
                        raise
                    self.sleep(self._pause(attempt, None))
                finally:
                    r.close()
            raise RuntimeError('недостижимо')  # pragma: no cover
        except BaseException:
            if part is not None:
                part.unlink(missing_ok=True)
            raise


def filename_from(resp: httpx.Response, fallback: str) -> str:
    cd = resp.headers.get('content-disposition', '')
    m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", cd, re.I) or re.search(r'filename="?([^";]+)"?', cd, re.I)
    if not m:
        return fallback
    name = unquote(m.group(1).strip())
    try:  # ЕИС иногда отдаёт кириллицу в latin-1
        name = name.encode('latin-1').decode('utf-8')
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    return name
