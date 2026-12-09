"""HTTP к ЕИС: не чаще 1 запроса в секунду, повтор при ошибке, прокси из EIS_PROXY.

ЕИС отвечает только на российские IP; с зарубежного адреса или через VPN запросы висят до таймаута.
"""
from __future__ import annotations

import os
import re
import time
from urllib.parse import unquote

import httpx

BASE = 'https://zakupki.gov.ru'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36'


class EisClient:
    def __init__(self, delay: float = 1.0, retries: int = 3, timeout: float = 40, proxy: str | None = None):
        self.delay, self.retries = delay, retries
        self._last = 0.0
        self.http = httpx.Client(headers={'User-Agent': UA, 'Accept-Language': 'ru-RU,ru;q=0.9'}, timeout=timeout,
                                 follow_redirects=True, proxy=proxy or os.environ.get('EIS_PROXY') or None)

    def get(self, url: str, **params) -> httpx.Response:
        if url.startswith('/'):
            url = BASE + url
        err: Exception | None = None
        for i in range(self.retries):
            wait = self.delay - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            try:
                r = self.http.get(url, params=params or None)
                if r.status_code in (429, 500, 502, 503, 504):
                    raise httpx.HTTPStatusError(f'HTTP {r.status_code}', request=r.request, response=r)
                r.raise_for_status()
                return r
            except httpx.HTTPError as e:  # повтор с паузой 2, 4, 8 с
                err = e
                time.sleep(2 ** (i + 1))
        raise RuntimeError(f'ЕИС не ответила: {url}: {err}')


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
