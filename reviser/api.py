"""FastAPI для фронта (контракт — reviser/contracts.py, ТЗ — docs/backend-spec.md).

GET  /                          демо-интерфейс (reviser/static/index.html)
GET  /api/health                {ok, model, llm, llm_local, embed_model, vision_model, libreoffice, msword, archives,
                                 norms_cache, version}
                                (?live=1 — только «процесс жив», для HEALTHCHECK; reviser/health.py)
GET  /api/config                модель по умолчанию, режимы проверки, эталоны, лимиты, есть ли демо-пакет
POST /api/jobs                  multipart files[] (+ model, use_llm) -> {"job_id", "package_id"} — пакет + проверка
POST /api/demo                  проверка демо-пакета (REVISER_DEMO_DIR) -> {"job_id", "package_id"}
GET  /api/jobs/{id}             -> {"stage", "steps", "result": JobResult | null, "error", "files_in", "package_id"}
GET  /api/jobs/{id}/report.docx сводный отчёт (?errors=&review=&fixes=&dismissed= — что включить)
GET  /api/jobs/{id}/report.pdf  тот же отчёт в PDF через LibreOffice (те же параметры; нет LibreOffice — 503)
GET  /api/jobs/{id}/review.zip  все рецензированные .docx (те же параметры)
GET  /api/jobs/{id}/review/{n}  один рецензированный .docx
GET  /api/eis/stats             статистика по выгрузке ЕИС (reviser/eis/stats.py), для экрана «Аналитика ЕИС»
GET  /api/eis/notices           проверенные закупки выгрузки (?type=&customer= + фильтры stats), со ссылкой на пакет
POST /api/eis/check             запустить проверку выгрузки в фоне (очередь, воркеры, продолжение после падения)
GET  /api/eis/check             ход фоновой проверки: сколько в очереди, проверено, ошибок, потрачено ₽
POST /api/eis/check/stop        остановить после текущих закупок
                                (?year=&region=&method=&object= — срез; kpi, by_month, top_bad_norms)
/api/packages/…, /api/jobs/{id}/files|findings|matrix|norms|report/preview — reviser/packages.py (экраны 01–07)

Пакеты и проверки хранятся в SQLite (reviser/store.py) и переживают перезапуск сервера.
"""

from __future__ import annotations

import logging
import os
import shutil
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import health as health_mod, logs, packages, retention, store
from .config import LLM_BASE_URL, LLM_MODEL
from .logs import ctx, safe_file

log = logging.getLogger('reviser.api')

STATIC = Path(__file__).parent / 'static'
DEMO_DIR = Path(os.environ.get('REVISER_DEMO_DIR', Path(__file__).resolve().parents[2] / 'пример Кейс 1'))
ALLOWED = packages.READABLE
# Только локальные модели (Ollama): тексты ТЗ не покидают контур. Теги проверяются при установке (ZAKUP-96).
MODELS = [
    ('gemma4:26b', 'Gemma 4 26B — локально, сервер с видеокартой 16–24 ГБ (4 из 4, 6 с)'),
    ('ministral-3:14b', 'Ministral 14B — локально, ноутбук с видеокартой 8 ГБ (4 из 4, 35 с)'),
]
# Оценка для карточки «Как проверять» (экран 07): среднее по последним 20 проверкам, пока их нет — эти константы
MODES = {'full': ('Полная проверка', 'модель находит требования, солвер сверяет', 90),
         'quick': ('Быстрая проверка', 'только правила и НПА, без модели', 15)}


@asynccontextmanager
async def lifespan(_app):
    logs.setup()
    stuck = store.recover_interrupted()
    log.info('сервер запущен', extra=ctx(stage='startup', version=health_mod.version(), model=LLM_MODEL,
                                         llm_local=health_mod.is_local_url(LLM_BASE_URL), interrupted=stuck,
                                         retention_days=retention.retention_days() or None))
    retention.start_auto()
    try:   # сервер упал посреди фоновой проверки выгрузки ЕИС — продолжаем (ZAKUP-84)
        from .eis.batch import resume_interrupted
        if resume_interrupted(_eis_root()):
            log.info('продолжена проверка выгрузки ЕИС', extra=ctx(stage='startup'))
    except Exception:  # noqa: BLE001 — выгрузка не должна мешать старту сервера
        log.exception('не удалось продолжить проверку выгрузки ЕИС')
    yield
    log.info('сервер остановлен', extra=ctx(stage='shutdown'))


app = FastAPI(title='ИИ-ревизор ТЗ', lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'], allow_headers=['*'])
app.include_router(packages.router)


@app.get('/')
def index():
    return FileResponse(STATIC / 'index.html')


def _modes() -> list[dict]:
    out = []
    for mid, (label, hint, eta) in MODES.items():
        rows = store.query("SELECT started_at, finished_at, cost_rub FROM jobs WHERE mode=? AND stage='done' "
                           'ORDER BY finished_at DESC LIMIT 20', (mid,))
        secs = [(store.datetime.fromisoformat(r['finished_at']) - store.datetime.fromisoformat(r['started_at'])).total_seconds()
                for r in rows if r['started_at'] and r['finished_at']]
        out.append({'id': mid, 'label': label, 'hint': hint,
                    'eta_sec': round(sum(secs) / len(secs)) if secs else eta,
                    'cost_rub': round(sum(r['cost_rub'] for r in rows) / len(rows), 2) if rows else 0.0})
    return out


@app.get('/api/health')
async def health(live: int = 0):
    return await health_mod.health(live=bool(live))


@app.get('/api/config')
def config():
    demo = sorted(p.name for p in DEMO_DIR.glob('*') if p.suffix.lower() in ALLOWED) if DEMO_DIR.is_dir() else []
    models = MODELS if any(m == LLM_MODEL for m, _ in MODELS) else [(LLM_MODEL, LLM_MODEL), *MODELS]
    return {'default_model': LLM_MODEL, 'models': [{'id': m, 'label': l} for m, l in models], 'demo_files': demo,
            'modes': _modes(), 'etalons': packages.etalons(),
            'limits': {'extensions': sorted(packages.ACCEPTED), 'max_file_mb': packages.MAX_FILE // 2**20,
                       'max_files': packages.MAX_FILES}}


@app.post('/api/jobs')
async def create_job(files: list[UploadFile] = File(...), model: str | None = Form(None), use_llm: bool = Form(True)):
    res = await packages.create_package(files)
    if not packages._input_files(res['id']):
        store.purge_package(res['id'])
        log.info('пакет без поддерживаемых файлов удалён', extra=ctx(package_id=res['id']))
        raise HTTPException(400, 'Нет файлов поддерживаемых форматов: .docx, .doc, .pdf')
    jid = packages.start_check(res['id'], 'full' if use_llm else 'quick', model)
    return {'job_id': jid, 'package_id': res['id']}


@app.post('/api/demo')
def demo_job(model: str | None = Form(None), use_llm: bool = Form(True)):
    if not DEMO_DIR.is_dir():
        raise HTTPException(404, 'Демо-пакет не найден: задайте REVISER_DEMO_DIR')
    paths = [p for p in sorted(DEMO_DIR.iterdir()) if p.suffix.lower() in ALLOWED]
    pkg = store.create_package(packages._title_from(paths))
    for p in paths:
        shutil.copy2(p, store.package_dir(pkg['id']) / 'in' / p.name)
    meta = packages.detect_meta(packages.quick_text(paths), ' '.join(p.name for p in paths))
    store.update_package(pkg['id'], files_count=len(paths), **meta)
    store.log('uploaded', pkg['id'], files=[p.name for p in paths], demo=True)
    log.info('демо-пакет загружен', extra=ctx(package_id=pkg['id'], files=[safe_file(p) for p in paths]))
    jid = packages.start_check(pkg['id'], 'full' if use_llm else 'quick', model)
    return {'job_id': jid, 'package_id': pkg['id']}


@app.get('/api/jobs/{job_id}')
def get_job(job_id: str):
    j = store.get_job(job_id)
    if not j:
        raise HTTPException(404, 'Проверка не найдена')
    out_dir = store.job_dir(j['package_id'], job_id) / 'out'
    started = store.datetime.fromisoformat(j['started_at'])
    end = store.datetime.fromisoformat(j['finished_at']) if j['finished_at'] else store.datetime.now().astimezone()
    out = {'job_id': job_id, 'package_id': j['package_id'], 'stage': j['stage'], 'mode': j['mode'],
           'model': j['model'], 'error': j['error'], 'steps': j['progress'] or [], 'result': None,
           'files_in': [p.name for p in packages._input_files(j['package_id'])],
           'elapsed': round((end - started).total_seconds(), 1), 'cost_rub': j['cost_rub']}
    if j['stage'] == 'done' and (out_dir / 'result.json').exists():
        out['result'] = packages.views.load(out_dir).result.model_dump()
        out['review_files'] = sorted(p.name for p in (out_dir / 'review').glob('*.docx'))
    return out


@app.get('/api/jobs/{job_id}/report.docx')
def report(job_id: str, errors: int = 1, review: int = 1, fixes: int = 1, dismissed: int = 0):
    return packages.report_response(job_id, errors=errors, review=review, fixes=fixes, dismissed=dismissed)


@app.get('/api/jobs/{job_id}/report.pdf')
def report_pdf(job_id: str, errors: int = 1, review: int = 1, fixes: int = 1, dismissed: int = 0):
    return packages.report_pdf_response(job_id, errors=errors, review=review, fixes=fixes, dismissed=dismissed)


@app.get('/api/jobs/{job_id}/review/{name}')
def review_one(job_id: str, name: str, errors: int = 1, review: int = 1, fixes: int = 1, dismissed: int = 0):
    _, d = packages.export_dir(job_id, errors, review, fixes, dismissed)
    p = d / 'review' / Path(name).name
    if not p.exists():
        raise HTTPException(404, 'Файл не найден')
    return FileResponse(p, filename=p.name)


@app.get('/api/jobs/{job_id}/review.zip')
def review(job_id: str, errors: int = 1, review: int = 1, fixes: int = 1, dismissed: int = 0):
    return packages.review_zip_response(job_id, errors=errors, review=review, fixes=fixes, dismissed=dismissed)


def _eis_root() -> Path:
    from .eis.store import ROOT as EIS_DEFAULT
    return Path(os.environ.get('REVISER_EIS_DIR', EIS_DEFAULT))


def _eis_db(year: int | None, region: str | None, method: str | None, object: str | None):  # noqa: A002
    from .eis.stats import filtered
    from .eis.store import connect
    root = _eis_root()
    if not (root / 'eis.sqlite').exists():
        raise HTTPException(404, 'выгрузки ЕИС нет: python -m reviser.eis search / download / check')
    return filtered(connect(root), year, region, method, object)


@app.get('/api/eis/stats')
def eis_stats(year: int | None = None, region: str | None = None, method: str | None = None,
              object: str | None = None):  # noqa: A002
    from .eis.stats import compute
    s = compute(_eis_db(year, region, method, object))
    s['filters'] = {'year': year, 'region': region, 'method': method, 'object': object}
    return s


@app.get('/api/eis/notices')
def eis_notices(type: str | None = None, customer: str | None = None,  # noqa: A002
                year: int | None = None, region: str | None = None, method: str | None = None,
                object: str | None = None, page: int = Query(1, ge=1),  # noqa: A002
                per_page: int = Query(50, ge=1, le=200)):
    """Закупки по типу ошибки или заказчику. package_id — пакет ревизора с тем же номером закупки (экран пакета),
    null — закупка есть только в выгрузке, открыть можно в ЕИС по url."""
    from .eis.stats import notices
    res = notices(_eis_db(year, region, method, object), type, customer, page, per_page)
    regs = [n['reg_number'] for n in res['items']]
    pkgs = {}
    if regs:
        for p in store.query(f'SELECT id, purchase_number FROM packages WHERE purchase_number IN '
                             f'({",".join("?" * len(regs))}) ORDER BY created_at', tuple(regs)):
            pkgs[p['purchase_number']] = p['id']          # при повторе — самый свежий пакет
    for n in res['items']:
        n['package_id'] = pkgs.get(n['reg_number'])
        n['url'] = n['url'] or f'https://zakupki.gov.ru/epz/order/extendedsearch/results.html?searchString={n["reg_number"]}'
    res['filters'] = {'year': year, 'region': region, 'method': method, 'object': object}
    return res


class EisCheck(BaseModel):
    llm: bool = False                    # по умолчанию правила, бесплатно
    model: str | None = None
    workers: int = Field(2, ge=1, le=16)
    budget_rub: float | None = Field(None, ge=0)
    limit: int | None = Field(None, ge=1)
    recheck: bool = False                # перепроверить и те, чьи файлы не менялись
    offline: bool = False                # статус НПА только из кэша


@app.post('/api/eis/check', status_code=202)
def eis_check_start(body: EisCheck | None = None):
    """Массовая проверка выгрузки в фоне: только result.json, без Word-рецензий (ZAKUP-84)."""
    from .eis.batch import RUNNER
    b = body or EisCheck()
    root = _eis_root()
    if not (root / 'eis.sqlite').exists():
        raise HTTPException(404, 'выгрузки ЕИС нет: python -m reviser.eis search / download / import')
    try:
        return RUNNER.start(root, use_llm=b.llm, model=b.model, workers=b.workers, budget_rub=b.budget_rub,
                            limit=b.limit, recheck=b.recheck, norms_online=not b.offline)
    except RuntimeError as e:
        raise HTTPException(409, str(e)) from e


@app.get('/api/eis/check')
def eis_check_status():
    from .eis.batch import RUNNER
    return RUNNER.status()


@app.post('/api/eis/check/stop')
def eis_check_stop():
    from .eis.batch import RUNNER
    return RUNNER.stop()
