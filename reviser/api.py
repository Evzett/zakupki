"""FastAPI для фронта (контракт — reviser/contracts.py).

GET  /                          демо-интерфейс (reviser/static/index.html)
GET  /api/config                модель по умолчанию, список моделей, есть ли демо-пакет
POST /api/jobs                  multipart files[] (+ model, use_llm) -> {"job_id"}
POST /api/demo                  запустить проверку на демо-пакете (REVISER_DEMO_DIR) -> {"job_id"}
GET  /api/jobs/{id}             -> {"stage", "result": JobResult | null, "error", "files_in"}
GET  /api/jobs/{id}/report.docx сводный отчёт
GET  /api/jobs/{id}/review.zip  все рецензированные .docx
GET  /api/jobs/{id}/review/{n}  один рецензированный .docx
GET  /api/eis/stats             статистика по выгрузке ЕИС (reviser/eis/stats.py), для экрана «Аналитика ЕИС»
"""
from __future__ import annotations

import os
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .config import LLM_MODEL
from .pipeline import run

app = FastAPI(title='ИИ-ревизор ТЗ')
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'], allow_headers=['*'])
JOBS: dict[str, dict] = {}
ROOT = Path(tempfile.gettempdir()) / 'reviser_jobs'
STATIC = Path(__file__).parent / 'static'
DEMO_DIR = Path(os.environ.get('REVISER_DEMO_DIR', Path(__file__).resolve().parents[2] / 'пример Кейс 1'))
ALLOWED = {'.docx', '.doc', '.pdf', '.txt', '.rtf'}
MODELS = [
    ('deepseek/deepseek-v4-flash', 'DeepSeek V4 Flash — по умолчанию'),
    ('google/gemma-4-26b-a4b-it', 'Gemma 4 26B-A4B — маленькая, открытые веса, самая быстрая'),
    ('qwen/qwen3.5-35b-a3b', 'Qwen3.5-35B-A3B — маленькая, открытые веса'),
    ('sber/gigachat-4', 'GigaChat-4 — отечественная, дешёвая'),
    ('google/gemini-3.1-flash-lite', 'Gemini 3.1 Flash Lite'),
]


def _start(paths: list[Path], d: Path, model: str | None, use_llm: bool) -> str:
    job_id = d.name
    JOBS[job_id] = {'stage': 'queued', 'result': None, 'error': None, 'dir': d, 'started': time.time(),
                    'files_in': [p.name for p in paths]}

    def work():
        try:
            res = run(paths, d / 'out', model=model or None, use_llm=use_llm,
                      progress=lambda st: JOBS[job_id].update(stage=st))
            res.job_id = job_id
            JOBS[job_id].update(stage='done', result=res.model_dump())
        except Exception as exc:  # noqa: BLE001
            JOBS[job_id].update(stage='failed', error=f'{type(exc).__name__}: {exc}')

    threading.Thread(target=work, daemon=True).start()
    return job_id


def _new_dir() -> Path:
    d = ROOT / uuid.uuid4().hex[:12]
    (d / 'in').mkdir(parents=True)
    return d


@app.get('/')
def index():
    return FileResponse(STATIC / 'index.html')


@app.get('/api/config')
def config():
    demo = sorted(p.name for p in DEMO_DIR.glob('*') if p.suffix.lower() in ALLOWED) if DEMO_DIR.is_dir() else []
    models = MODELS if any(m == LLM_MODEL for m, _ in MODELS) else [(LLM_MODEL, LLM_MODEL), *MODELS]
    return {'default_model': LLM_MODEL, 'models': [{'id': m, 'label': l} for m, l in models], 'demo_files': demo}


@app.post('/api/jobs')
async def create_job(files: list[UploadFile] = File(...), model: str | None = Form(None), use_llm: bool = Form(True)):
    d = _new_dir()
    paths = []
    for f in files:
        name = Path(f.filename or 'file').name
        if Path(name).suffix.lower() not in ALLOWED:
            continue
        p = d / 'in' / name
        with p.open('wb') as out:
            shutil.copyfileobj(f.file, out)
        paths.append(p)
    if not paths:
        raise HTTPException(400, 'Нет файлов поддерживаемых форматов: .docx, .doc, .pdf')
    return {'job_id': _start(paths, d, model, use_llm)}


@app.post('/api/demo')
def demo_job(model: str | None = Form(None), use_llm: bool = Form(True)):
    if not DEMO_DIR.is_dir():
        raise HTTPException(404, f'Демо-пакет не найден: задайте REVISER_DEMO_DIR')
    d = _new_dir()
    paths = []
    for p in sorted(DEMO_DIR.iterdir()):
        if p.suffix.lower() in ALLOWED:
            shutil.copy2(p, d / 'in' / p.name)
            paths.append(d / 'in' / p.name)
    return {'job_id': _start(paths, d, model, use_llm)}


@app.get('/api/jobs/{job_id}')
def get_job(job_id: str):
    j = JOBS.get(job_id)
    if not j:
        raise HTTPException(404)
    out = {k: v for k, v in j.items() if k != 'dir'}
    out['elapsed'] = round(time.time() - j['started'], 1)
    if j['result']:
        out['review_files'] = sorted(p.name for p in (j['dir'] / 'out' / 'review').glob('*.docx'))
    return out


def _job_dir(job_id: str) -> Path:
    p = JOBS.get(job_id, {}).get('dir')
    if not p:
        raise HTTPException(404)
    return p


@app.get('/api/jobs/{job_id}/report.docx')
def report(job_id: str):
    p = _job_dir(job_id) / 'out' / 'report.docx'
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, filename='Отчёт ревизора.docx')


@app.get('/api/jobs/{job_id}/review/{name}')
def review_one(job_id: str, name: str):
    p = _job_dir(job_id) / 'out' / 'review' / Path(name).name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, filename=p.name)


@app.get('/api/jobs/{job_id}/review.zip')
def review(job_id: str):
    p = _job_dir(job_id)
    z = p / 'review.zip'
    with zipfile.ZipFile(z, 'w') as zf:
        for f in (p / 'out' / 'review').glob('*.docx'):
            zf.write(f, f.name)
    return FileResponse(z, filename='Рецензия.zip')


@app.get('/api/eis/stats')
def eis_stats():
    from .eis.stats import compute
    from .eis.store import ROOT as EIS_DEFAULT, connect
    root = Path(os.environ.get('REVISER_EIS_DIR', EIS_DEFAULT))
    if not (root / 'eis.sqlite').exists():
        raise HTTPException(404, 'выгрузки ЕИС нет: python -m reviser.eis search / download / check')
    return compute(connect(root))
