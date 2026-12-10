"""Смоук-тест стенда перед защитой (ZAKUP-100): пакет через API до Word.

    python scripts/smoke.py --url http://localhost:8000              # «Хета» (кнопка «Демо»), с моделью
    python scripts/smoke.py --url http://localhost:8000 --no-llm     # без модели: только правила и НПА
    python scripts/smoke.py --files путь/к/пакету/*.docx --no-llm    # свой пакет через POST /api/jobs
    python scripts/smoke.py --dir путь/к/пакету --gold --no-llm      # свой пакет + сверка с эталоном case1

Шаги:
1. GET /api/health (нет ручки — GET /api/config): сервер отвечает; поля health без ключа; КРАСНЫЙ, если
   модель недоступна (или RouterAI не принял ключ); предупреждения — нет LibreOffice, 7-Zip, кэша НПА.
2. POST /api/demo (или POST /api/jobs с --files/--dir) -> job_id; GET /api/jobs/{id} раз в 2 с до stage=done
   (или failed, или 5 минут); этапы печатаются по мере смены.
3. result.findings: замечания с type из arithmetic, value_mismatch, threshold_mismatch, unit_mismatch — число и
   заголовки. Для «Хеты» (и с --gold) — сверка с обязательными из data/gold/case1.json (required: true):
   по type и по цитатам, тем же сопоставлением, что tests/e2e/test_case1.py.
4. GET /api/jobs/{id}/report.docx и /review.zip: отчёт открывается python-docx; в архиве каждый .docx
   открывается, и комментарии (word/comments.xml) есть хотя бы в одном.
5. Итог ЗЕЛЁНЫЙ / КРАСНЫЙ, время каждого шага, код выхода 0 / 1.

Зелёный — все шаги прошли: сервер ответил (и модель доступна, если без --no-llm), проверка дошла до done,
есть замечания-противоречия, для эталона найдены все обязательные, отчёт и рецензии открываются.
Сетевые ошибки и таймауты — КРАСНЫЙ с причиной, без трейсбека.

Только стандартная библиотека + httpx + python-docx; pytest не нужен.
main(argv, client=...) принимает готовый httpx.Client (в тестах — TestClient приложения, без сети).
"""
from __future__ import annotations

import argparse
import io
import itertools
import json
import math
import re
import sys
import time
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
GOLD_PATH = ROOT / 'data' / 'gold' / 'case1.json'
NUMERIC = ('arithmetic', 'value_mismatch', 'threshold_mismatch', 'unit_mismatch')
READABLE = {'.docx', '.doc', '.pdf'}
NUM = re.compile(r'\d+(?:[.,]\d+)?')
HEALTH_FIELDS = ('ok', 'model', 'llm', 'llm_local', 'embed_model', 'vision_model', 'libreoffice', 'msword',
                 'archives', 'norms_cache', 'version')


class Red(Exception):
    """Шаг не прошёл: текст — понятная причина для человека."""


# ---------- сопоставление с эталоном (как tests/e2e/test_case1.py, но на словарях из JSON) ----------

def numbers(text: str) -> list[float]:
    return [float(x.replace(',', '.')) for x in NUM.findall(text.replace(' ', ' '))]


def side_ok(side: dict, ev: dict) -> bool:
    if side.get('file') and not re.search(side['file'], ev.get('file', ''), re.I):
        return False
    if side.get('text') and not re.search(side['text'], ev.get('quote', ''), re.I):
        return False
    if side.get('values'):
        got = numbers(ev.get('quote', ''))
        if not any(math.isclose(v, n, rel_tol=1e-6) for v in side['values'] for n in got):
            return False
    return True


def matches(err: dict, f: dict) -> bool:
    m = err['match']
    if f.get('type') not in m['types']:
        return False
    if m.get('title') and not re.search(m['title'], f.get('title', ''), re.I):
        return False
    sides, evidence = m.get('sides', []), f.get('evidence') or []
    if len(evidence) < len(sides):
        return False
    return not sides or any(all(side_ok(s, e) for s, e in zip(sides, perm))
                            for perm in itertools.permutations(evidence, len(sides)))


def load_required(path: Path = GOLD_PATH) -> list[dict]:
    return [e for e in json.loads(path.read_text(encoding='utf-8'))['errors'] if e['required']]


# ---------- шаги ----------

class Smoke:
    def __init__(self, client: httpx.Client, args: argparse.Namespace, out=None):
        self.c, self.a = client, args
        self.out = out or sys.stdout
        self.job_id: str | None = None
        self.result: dict | None = None
        self.warnings: list[str] = []

    def p(self, *parts) -> None:
        print(*parts, file=self.out, flush=True)

    def warn(self, text: str) -> None:
        self.warnings.append(text)
        self.p(f'  ВНИМАНИЕ: {text}')

    def get(self, path: str, **kw) -> httpx.Response:
        return self.c.get(path, **kw)

    @staticmethod
    def detail(r: httpx.Response) -> str:
        try:
            d = r.json()
            return str(d.get('detail', d)) if isinstance(d, dict) else str(d)
        except ValueError:
            return r.text[:300]

    # 1
    def server(self) -> None:
        r = self.get('/api/health')
        if r.status_code == 404:
            self.p('  /api/health нет на сервере — проверяю /api/config')
            r = self.get('/api/config')
            if r.status_code != 200:
                raise Red(f'/api/config ответил {r.status_code}: {self.detail(r)}')
            self.p(f'  сервер отвечает, модель по умолчанию: {r.json().get("default_model")}')
            return
        if r.status_code != 200:
            raise Red(f'/api/health ответил {r.status_code}: {self.detail(r)}')
        h = r.json()
        self.p('  ' + ', '.join(f'{k}={h[k]}' for k in HEALTH_FIELDS if k in h))  # только известные поля, без ключа
        if not h.get('libreoffice') and h.get('msword'):
            self.warn('LibreOffice не найден: .doc переведёт MS Word, но отчёта в PDF не будет (Word — да)')
        elif not h.get('libreoffice'):
            self.warn('LibreOffice не найден: .doc (котельная «Хеты») не прочитается с таблицами')
        if h.get('archives') is False:
            self.warn('нет 7-Zip / unrar / bsdtar: архивы .rar и .7z не примутся (ZIP — работает)')
        if not h.get('norms_cache'):
            self.warn('кэш НПА не прогрет (cache/norms.sqlite): без сети статусы НПА не проверятся')
        if self.a.no_llm:
            if not h.get('ok'):
                self.p('  ok=false — при --no-llm это не ошибка: модель не нужна')
            return
        if h.get('llm_local') is False:
            self.p(f'  модель {h.get("model")} облачная (RouterAI): так для прототипа по решению 10.12; '
                   'документы заказчика — только в закрытом контуре (ZAKUP-96)')
        if h.get('llm') is False:
            hint = ('проверьте ROUTERAI_BASE_URL и ROUTERAI_API_KEY в .env' if h.get('llm_local') is False
                    else 'запустите Ollama')
            raise Red(f'модель {h.get("model")} недоступна (llm=false): {hint} '
                      'или гоняйте смоук с --no-llm (проверка только правилами и НПА)')

    # 2
    def start(self) -> None:
        data = {'use_llm': 'false' if self.a.no_llm else 'true'}
        if self.a.files:
            paths = collect(self.a.files)
            if not paths:
                raise Red('в --files/--dir нет файлов .docx, .doc или .pdf')
            self.p(f'  свой пакет: {len(paths)} файл(ов): {", ".join(p.name for p in paths)}')
            files = [('files', (p.name, p.read_bytes(), 'application/octet-stream')) for p in paths]
            r = self.c.post('/api/jobs', files=files, data=data)
        else:
            cfg = self.get('/api/config')
            demo = cfg.json().get('demo_files') if cfg.status_code == 200 else None
            if demo is not None and not demo:
                raise Red('демо-пакета нет на сервере: положите пакет «Хета» в data/demo '
                          '(или задайте REVISER_DEMO_DIR) — или укажите свой пакет через --files/--dir')
            if demo:
                self.p(f'  демо-пакет на сервере: {len(demo)} файл(ов)')
            r = self.c.post('/api/demo', data=data)
            if r.status_code in (400, 404):
                raise Red(f'демо-пакета нет на сервере ({self.detail(r)}): положите пакет «Хета» в data/demo '
                          '(или задайте REVISER_DEMO_DIR) — или укажите свой пакет через --files/--dir')
        if r.status_code != 200:
            raise Red(f'сервер не принял пакет: {r.status_code} {self.detail(r)}')
        self.job_id = r.json()['job_id']
        self.p(f'  job_id={self.job_id}, режим: {"без модели (quick)" if self.a.no_llm else "с моделью (full)"}')

    def poll(self) -> None:
        t0, last = time.monotonic(), None
        while True:
            r = self.get(f'/api/jobs/{self.job_id}')
            if r.status_code != 200:
                raise Red(f'GET /api/jobs/{self.job_id} ответил {r.status_code}: {self.detail(r)}')
            j = r.json()
            now = (j['stage'], tuple((s.get('state'), s.get('detail')) for s in j.get('steps') or []))
            if now != last:
                last = now
                steps = ' · '.join(f'{s["title"]}: {s["state"]}' + (f' ({s["detail"]})' if s.get('detail') else '')
                                   for s in j.get('steps') or [])
                self.p(f'  [{time.monotonic() - t0:6.1f} с] stage={j["stage"]}' + (f' — {steps}' if steps else ''))
            if j['stage'] == 'done':
                if not j.get('result'):
                    raise Red('stage=done, но result пустой')
                self.result = j['result']
                return
            if j['stage'] == 'failed':
                raise Red(f'проверка упала: {j.get("error") or "без текста ошибки"}')
            if time.monotonic() - t0 > self.a.timeout:
                raise Red(f'проверка не закончилась за {self.a.timeout:.0f} с (застряла на этапе «{j["stage"]}»)')
            time.sleep(self.a.interval)

    # 3
    def findings(self) -> None:
        fs = self.result.get('findings') or []
        num = [f for f in fs if f.get('type') in NUMERIC]
        self.p(f'  замечаний всего: {len(fs)}, противоречий в числах ({", ".join(NUMERIC)}): {len(num)}')
        for f in num:
            self.p(f'    {f.get("finding_id", "?")} {f["type"]} [{f.get("severity")}] {f.get("title", "")[:100]}')
        if not num:
            raise Red('нет ни одного замечания-противоречия в числах')
        if not self.a.gold:
            self.p('  сверка с эталоном case1 пропущена (свой пакет; включить — --gold)')
            return
        required = load_required()
        types = {f['type'] for f in num}
        by_type = [e for e in required if e['type'] in types]
        self.p(f'  эталон data/gold/case1.json, обязательные: по type {len(by_type)}/{len(required)}')
        missing = []
        for e in required:
            f = next((f for f in fs if matches(e, f)), None)
            self.p(f'    {"+" if f else "-"} {e["id"]} {e["type"]}: {e["title"][:70]}'
                   + (f' -> {f.get("finding_id")}' if f else ' -> не найдено'))
            if not f:
                missing.append(e['id'])
        self.p(f'  обязательные по цитатам (как e2e): {len(required) - len(missing)}/{len(required)}')
        if missing:
            raise Red(f'не найдены обязательные противоречия эталона: {", ".join(missing)}')

    # 4
    def downloads(self) -> None:
        r = self.get(f'/api/jobs/{self.job_id}/report.docx')
        if r.status_code != 200:
            raise Red(f'report.docx: {r.status_code} {self.detail(r)}')
        paras = open_docx(r.content, 'report.docx')
        self.p(f'  report.docx: {len(r.content) // 1024} КБ, абзацев: {paras}')
        r = self.get(f'/api/jobs/{self.job_id}/review.zip')
        if r.status_code != 200:
            raise Red(f'review.zip: {r.status_code} {self.detail(r)}')
        try:
            zf = zipfile.ZipFile(io.BytesIO(r.content))
        except zipfile.BadZipFile:
            raise Red('review.zip — не zip-архив') from None
        names = [n for n in zf.namelist() if n.lower().endswith('.docx')]
        if not names:
            raise Red('в review.zip нет ни одного .docx')
        with_comments = 0
        for n in names:
            data = zf.read(n)
            open_docx(data, n)
            k = count_comments(data)
            with_comments += bool(k)
            self.p(f'    {n}: открывается, комментариев: {k}')
            if not k:
                self.warn(f'{n}: нет комментариев (в этом файле нет замечаний?)')
        self.p(f'  review.zip: {len(names)} .docx, с комментариями: {with_comments}')
        if not with_comments:
            raise Red('ни в одном рецензированном .docx нет комментариев (word/comments.xml)')


def open_docx(data: bytes, name: str) -> int:
    from docx import Document
    try:
        return len(Document(io.BytesIO(data)).paragraphs)
    except Exception as exc:                    # битый файл — причина, а не трейсбек
        raise Red(f'{name} не открывается python-docx: {type(exc).__name__}: {exc}') from None


def count_comments(data: bytes) -> int:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if 'word/comments.xml' not in z.namelist():
            return 0
        return len(re.findall(rb'<w:comment\b', z.read('word/comments.xml')))


def collect(items: list[str]) -> list[Path]:
    out = []
    for it in items:
        p = Path(it)
        if p.is_dir():
            out += sorted(q for q in p.iterdir() if q.is_file() and q.suffix.lower() in READABLE)
        elif p.is_file():
            out.append(p)
        else:
            raise Red(f'нет такого файла или папки: {it}')
    return out


def parse(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description='Смоук-тест стенда: пакет через API до Word (ZAKUP-100)')
    ap.add_argument('--url', default='http://localhost:8000', help='адрес стенда (по умолчанию %(default)s)')
    ap.add_argument('--no-llm', action='store_true', help='проверка без модели: use_llm=false, ok=false не ошибка')
    src = ap.add_mutually_exclusive_group()
    src.add_argument('--files', nargs='+', metavar='PATH', help='свой пакет (файлы или папки) через POST /api/jobs')
    src.add_argument('--dir', metavar='DIR', help='свой пакет — все .docx/.doc/.pdf из папки')
    ap.add_argument('--gold', action='store_true', help='сверять с эталоном case1 и для своего пакета')
    ap.add_argument('--timeout', type=float, default=300, help='сколько ждать проверку, с (по умолчанию %(default)s)')
    ap.add_argument('--interval', type=float, default=2, help='опрос GET /api/jobs/{id}, с (по умолчанию %(default)s)')
    ap.add_argument('--http-timeout', type=float, default=30, help='таймаут одного HTTP-запроса, с (по умолчанию %(default)s)')
    a = ap.parse_args(argv)
    if a.dir:
        a.files = [a.dir]
    a.gold = a.gold or not a.files            # «Хета» (демо) — всегда с эталоном
    return a


def main(argv: list[str] | None = None, client: httpx.Client | None = None, out=None) -> int:
    a = parse(argv)
    own = client is None
    c = client or httpx.Client(base_url=a.url.rstrip('/'), follow_redirects=True,
                               timeout=httpx.Timeout(a.http_timeout, write=max(a.http_timeout, 120)))
    s = Smoke(c, a, out)
    src = 'свой пакет' if a.files else 'демо-пакет «Хета»'
    s.p(f'Смоук {a.url} — {src}, {"без модели" if a.no_llm else "с моделью"}'
        f'{", эталон case1" if a.gold else ""}')
    steps = [('1. Сервер отвечает', s.server), ('2. Проверка пакета', lambda: (s.start(), s.poll())),
             ('3. Замечания', s.findings), ('4. Отчёт и рецензии Word', s.downloads)]
    times: list[tuple[str, float, str]] = []
    failed = None
    try:
        for name, fn in steps:
            s.p(f'\n{name}')
            t = time.monotonic()
            try:
                fn()
            except Red as exc:
                failed = (name, str(exc))
            except httpx.ConnectTimeout:            # Windows: на закрытый порт часто таймаут, а не отказ
                failed = (name, f'сервер {a.url} не отвечает (таймаут соединения)')
            except httpx.TimeoutException as exc:
                failed = (name, f'таймаут запроса к {a.url}: {type(exc).__name__}')
            except httpx.ConnectError:
                failed = (name, f'сервер {a.url} не отвечает (соединение отклонено или нет хоста)')
            except httpx.HTTPError as exc:
                failed = (name, f'ошибка сети: {type(exc).__name__}: {exc}')
            except (ValueError, KeyError) as exc:
                failed = (name, f'неожиданный ответ сервера: {type(exc).__name__}: {exc}')
            times.append((name, time.monotonic() - t, 'КРАСНЫЙ' if failed else 'ok'))
            if failed:
                s.p(f'  ОШИБКА: {failed[1]}')
                break
    except KeyboardInterrupt:
        failed = ('прервано', 'остановлено вручную (Ctrl+C)')
    finally:
        if own:
            c.close()
    s.p('\nИтог')
    for name, sec, st in times:
        s.p(f'  {name:<28} {sec:7.1f} с  {st}')
    for name, _ in steps[len(times):]:
        s.p(f'  {name:<28}       —    не выполнялся')
    if s.warnings:
        s.p(f'  предупреждений: {len(s.warnings)}')
    if failed:
        s.p(f'КРАСНЫЙ — {failed[0]}: {failed[1]}')
        return 1
    s.p(f'ЗЕЛЁНЫЙ — {sum(t for _, t, _ in times):.1f} с')
    return 0


if __name__ == '__main__':
    sys.exit(main())
