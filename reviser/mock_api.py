"""Мок-API для фронта (ZAKUP-98): те же пути и формат, что у настоящего API (reviser/api.py, reviser/packages.py)
и ТЗ на бэкенд (docs/backend-spec.md, 4.1–4.9), без модели, базы и конвейера.

    python -m uvicorn reviser.mock_api:app --port 8001

Данные — data/mock/*.json (папка — переменная REVISER_MOCK_DIR). Их записывает scripts/record_mock.py из ответов
настоящего API на синтетическом пакете, поэтому мок и бэкенд не расходятся. Состояние — в памяти, перезапуск
возвращает всё к записанному:
- фильтры GET /api/packages (status, customer, object, period, q, sort, page) работают по списку в памяти;
  «сегодня» для period и clean_week — дата самого свежего пакета, чтобы мок не «старел»;
- POST …/decision меняет decision и пересчитывает counts и status пакета;
- POST /api/packages/{id}/check запускает «проверку»: шаг продвигается каждые 2 с, через 8 с stage=done.
  У пакета «Дудинка» (статус checking) проверка начинается с первого запроса GET /api/jobs/{id};
- все проверки отдают вкладки одного записанного пакета (у «Хеты» — родные; у остальных — те же данные);
- Word и ZIP — заглушки с пометкой «мок».
Вкладка «Сверка с типовым ТЗ» (GET /api/jobs/{id}/etalon) — данные собраны вручную по data/etalons/boiler.json:
в настоящем API этой ручки пока нет (ZAKUP-94).
"""
from __future__ import annotations

import copy
import io
import json
import os
import time
import uuid
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
MOCK_DIR = Path(os.environ.get('REVISER_MOCK_DIR', ROOT / 'data' / 'mock'))
STEP_SEC = 2.0                      # шаг проверки продвигается каждые 2 с, 4 шага — через 8 с готово

# Те же константы, что в reviser/packages.py (не импортируем: мок не тянет конвейер и базу)
STATUS_RU = {'new': 'Не проверялся', 'checking': 'Проверяется', 'has_errors': 'Есть ошибки',
             'review': 'Нужно проверить', 'clean': 'Без ошибок', 'returned': 'Возвращён заказчику',
             'failed': 'Ошибка проверки'}
PERIODS = {'today': timedelta(days=1), 'week': timedelta(days=7), 'month': timedelta(days=31)}
SEV_ORDER = {'error': 0, 'warning': 1, 'review': 2}
BAD_NORMS = ('cancelled', 'replaced')

app = FastAPI(title='ИИ-ревизор ТЗ — мок для фронта')
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'], allow_headers=['*'])

D: dict = {}                        # записанные ответы: data/mock/{имя}.json → D[имя]
S: dict = {}                        # состояние в памяти


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec='seconds')


def reset() -> None:
    """Загрузить data/mock заново и сбросить состояние (для тестов и перезапуска)."""
    D.clear()
    for p in sorted(MOCK_DIR.glob('*.json')):
        D[p.stem] = json.loads(p.read_text(encoding='utf-8'))
    pkgs, jobs, files = {}, {}, {}
    main_pid, main_jid = D['package']['id'], D['job']['job_id']
    for n, item in enumerate(copy.deepcopy(D['packages']['items'])):
        item.setdefault('updated_at', item['created_at'])
        pid = item['id']
        jid = main_jid if pid == main_pid else f'j0b{n + 1:09d}'
        item['job_id'] = jid
        running = item['status'] == 'checking'
        jobs[jid] = {'package_id': pid, 'mode': 'full', 'model': None, 'started': None if running else 0.0,
                     'finished_at': None if running else item['created_at']}
        files[pid] = copy.deepcopy(D['package']['files'] if pid == main_pid else D['upload']['files'][:item['files_count']])
        pkgs[pid] = item
    S.clear()
    S.update(packages=pkgs, jobs=jobs, files=files, decisions={}, history={})


reset()


# ---------- вспомогательное ----------

def _pkg(pid: str) -> dict:
    if pid not in S['packages']:
        raise HTTPException(404, 'Пакет не найден')
    return S['packages'][pid]


def _log(pid: str, kind: str, job_id: str | None = None, **payload) -> None:
    S['history'].setdefault(pid, []).append({'kind': kind, 'job_id': job_id, 'payload': payload, 'at': _now()})


def _job(jid: str) -> dict:
    if jid not in S['jobs']:
        raise HTTPException(404, 'Проверка не найдена')
    return S['jobs'][jid]


def _stage(j: dict) -> tuple[str, int]:
    """Этап и номер шага (0–3, 4 — готово) по часам проверки."""
    if j['started'] is None:
        j['started'] = time.monotonic()
    if j['started'] == 0.0:
        return 'done', 4
    idx = min(4, int((time.monotonic() - j['started']) // STEP_SEC))
    return (D['job']['steps'][idx]['key'] if idx < 4 else 'done'), idx


def _tick(jid: str) -> tuple[str, int]:
    """Продвинуть часы; когда проверка дошла до конца — один раз пересчитать пакет, как настоящий конвейер."""
    j = _job(jid)
    stage, idx = _stage(j)
    if stage == 'done' and j['finished_at'] is None:
        j['finished_at'] = _now()
        p = S['packages'].get(j['package_id'])
        if p and p['job_id'] == jid:
            p['status'] = 'checking'               # повторная проверка снимает «возвращён»
            _refresh(j['package_id'])
            p['progress'] = None
            _log(j['package_id'], 'check_done', jid, findings=D['findings']['total'])
    return stage, idx


def _done(jid: str) -> dict:
    j = _job(jid)
    stage, _ = _tick(jid)
    if stage != 'done':
        raise HTTPException(409, f'Проверка ещё не готова: {stage}')
    return j


def _dec(jid: str) -> dict:
    return S['decisions'].setdefault(jid, {})


def _cards(jid: str) -> list[dict]:
    dec = _dec(jid)
    out = []
    for c in copy.deepcopy(D['findings']['items']):
        d = dec.get(c['finding_id']) or {}
        c['decision'], c['decision_comment'] = d.get('decision', 'open'), d.get('comment')
        out.append(c)
    return out


def _counts(jid: str) -> dict:
    open_ = [c for c in _cards(jid) if c['decision'] == 'open']
    return {'errors': sum(c['severity'] == 'error' for c in open_), 'review': sum(c['severity'] != 'error' for c in open_),
            'scans': sum(f['readable'] == 'scan' for f in S['files'][_job(jid)['package_id']]),
            'norms_bad': D['norms']['counts']['bad']}


def _refresh(pid: str) -> dict:
    """Счётчики и статус по решениям (раздел 3 ТЗ): «возвращён» ставится только вручную."""
    p = S['packages'][pid]
    c = _counts(p['job_id'])
    p['counts'] = c
    if p['status'] != 'returned':
        p['status'] = 'has_errors' if c['errors'] else 'review' if c['review'] else 'clean'
    p['status_ru'], p['updated_at'] = STATUS_RU[p['status']], _now()
    return p


def _item(p: dict) -> dict:
    p = copy.deepcopy(p)
    if p['status'] == 'checking' and S['jobs'][p['job_id']]['started'] is not None:
        stage, idx = _tick(p['job_id'])
        if stage != 'done':
            p['progress'] = {'step': D['job']['steps'][idx]['title'], 'percent': idx * 25, 'stage': stage}
        else:
            p = copy.deepcopy(S['packages'][p['id']])
    p['files_count'] = len(S['files'][p['id']]) or p['files_count']
    return p


def _ref_now() -> datetime:
    """«Сегодня» мока — дата самого свежего пакета: фильтр «за неделю» не пустеет со временем."""
    return max(datetime.fromisoformat(p['created_at']) for p in S['packages'].values())


# ---------- экран 01: список пакетов ----------

@app.get('/api/packages')
def list_packages(status: str | None = None, customer: str | None = None, object: str | None = None,  # noqa: A002
                  period: str = 'all', q: str | None = None, sort: str = '-created_at',
                  page: int = Query(1, ge=1), per_page: int = Query(20, ge=1, le=200)):
    items = [_item(p) for p in S['packages'].values()]
    if status:
        st = {s for s in status.split(',') if s}
        items = [p for p in items if p['status'] in st]
    if customer:
        items = [p for p in items if p['customer'] == customer]
    if object:
        items = [p for p in items if p['object_type'] == object]
    if period in PERIODS:
        since = _ref_now() - PERIODS[period]
        items = [p for p in items if datetime.fromisoformat(p['created_at']) >= since]
    if q:
        ql = q.lower()
        items = [p for p in items if any(ql in (p.get(k) or '').lower() for k in ('title', 'purchase_number', 'customer'))]
    col = sort.lstrip('-')
    key = {'errors': lambda p: p['counts']['errors']}.get(
        col, lambda p: p.get(col if col in ('created_at', 'updated_at', 'title', 'status') else 'created_at') or '')
    items.sort(key=key, reverse=sort.startswith('-'))
    return {'items': items[(page - 1) * per_page: page * per_page], 'total': len(items), 'page': page, 'per_page': per_page}


@app.get('/api/packages/summary')
def packages_summary():
    items = [_item(p) for p in S['packages'].values()]
    week = _ref_now() - timedelta(days=7)
    return {'has_errors': sum(p['status'] == 'has_errors' for p in items),
            'checking': sum(p['status'] == 'checking' for p in items),
            'clean_week': sum(p['status'] == 'clean' and datetime.fromisoformat(p['updated_at']) >= week for p in items),
            'norms_bad_packages': sum(p['counts']['norms_bad'] > 0 for p in items),
            'norms_bad': sum(p['counts']['norms_bad'] for p in items),
            'total': len(items)}


@app.get('/api/packages/filters')
def packages_filters():
    items = list(S['packages'].values())
    present = {p['status'] for p in items}
    return {'customers': sorted({p['customer'] for p in items if p['customer']}),
            'objects': sorted({p['object_type'] for p in items if p['object_type']}),
            'statuses': [{'id': k, 'label': v} for k, v in STATUS_RU.items() if k in present]}


# ---------- экран 07: новая проверка ----------

def _new_package() -> dict:
    up = copy.deepcopy(D['upload'])
    pid = uuid.uuid4().hex[:12]
    p = {'id': pid, 'title': up['title'], 'purchase_number': up['purchase_number'], 'customer': up['customer'],
         'object_type': up['object_type'], 'files_count': len(up['files']), 'status': 'new', 'status_ru': STATUS_RU['new'],
         'counts': {'errors': 0, 'review': 0, 'scans': 0, 'norms_bad': 0}, 'progress': None, 'job_id': None,
         'created_at': _now(), 'updated_at': _now()}
    S['packages'][pid], S['files'][pid] = p, up['files']
    _log(pid, 'uploaded', files=[f['name'] for f in up['files']])
    return {**up, 'id': pid}


def _start(pid: str, mode: str = 'full', model: str | None = None) -> str:
    jid = uuid.uuid4().hex[:12]
    S['jobs'][jid] = {'package_id': pid, 'mode': mode, 'model': model, 'started': time.monotonic(), 'finished_at': None}
    p = S['packages'][pid]
    p.update(job_id=jid, status='checking', status_ru=STATUS_RU['checking'], updated_at=_now(),
             progress={'step': D['job']['steps'][0]['title'], 'percent': 0, 'stage': 'ingest'})
    _log(pid, 'check_started', jid, mode=mode, model=model)
    return jid


@app.post('/api/packages')
async def create_package(files: list[UploadFile] = File(...), title: str | None = None):
    """Файлы не разбираем: в ответе — пример из ТЗ с 6 файлами (4 «прочитаем», 2 «скан»)."""
    up = _new_package()
    if title:
        S['packages'][up['id']]['title'] = up['title'] = title
    return up


def _readable(name: str, size: int) -> dict:
    suf = Path(name).suffix.lower()
    r = {'.docx': ('ok', 'прочитаем'), '.pdf': ('ok', 'прочитаем'), '.doc': ('convert', 'старый формат — переведём в DOCX')}
    state, note = r.get(suf, ('unsupported', f'формат {suf or "без расширения"} не читаем — сохраните в DOCX или PDF'))
    return {'name': Path(name).name, 'size': size, 'readable': state, 'note': note}


@app.post('/api/packages/{pid}/files')
async def add_files(pid: str, files: list[UploadFile] = File(...)):
    _pkg(pid)
    new = [_readable(f.filename or 'file', len(await f.read())) for f in files]
    S['files'][pid] = [f for f in S['files'][pid] if f['name'] not in {n['name'] for n in new}] + \
                      [f for f in new if f['readable'] != 'unsupported']
    S['packages'][pid]['files_count'] = len(S['files'][pid])
    return {'files': S['files'][pid] + [f for f in new if f['readable'] == 'unsupported']}


@app.delete('/api/packages/{pid}/files/{name}')
def delete_file(pid: str, name: str):
    _pkg(pid)
    if name not in {f['name'] for f in S['files'][pid]}:
        raise HTTPException(404, 'Файл не найден')
    S['files'][pid] = [f for f in S['files'][pid] if f['name'] != name]
    S['packages'][pid]['files_count'] = len(S['files'][pid])
    return {'files': S['files'][pid]}


class CheckBody(BaseModel):
    mode: Literal['full', 'quick'] = 'full'
    model: str | None = None
    etalon_id: str | None = None


@app.post('/api/packages/{pid}/check')
def check_package(pid: str, body: CheckBody | None = None):
    _pkg(pid)
    body = body or CheckBody()
    return {'job_id': _start(pid, body.mode, body.model)}


@app.post('/api/jobs')
async def create_job(files: list[UploadFile] = File(...), model: str | None = Form(None), use_llm: bool = Form(True)):
    up = _new_package()
    return {'job_id': _start(up['id'], 'full' if use_llm else 'quick', model), 'package_id': up['id']}


@app.post('/api/demo')
def demo_job(model: str | None = Form(None), use_llm: bool = Form(True)):
    up = _new_package()
    return {'job_id': _start(up['id'], 'full' if use_llm else 'quick', model), 'package_id': up['id']}


@app.get('/api/jobs/{job_id}')
def get_job(job_id: str):
    j = _job(job_id)
    stage, idx = _tick(job_id)
    out = copy.deepcopy(D['job'])
    steps = out['steps']
    for i, s in enumerate(steps):
        if i < idx:
            s['state'] = 'done'
        else:
            s['state'] = 'now' if i == idx else 'wait'
            s.pop('detail', None)
    elapsed = 8.0 if j['started'] == 0.0 else round(time.monotonic() - j['started'], 1)
    out.update(job_id=job_id, package_id=j['package_id'], stage=stage, mode=j['mode'], model=j['model'], steps=steps,
               files_in=[f['name'] for f in S['files'][j['package_id']] if f['readable'] != 'unsupported'],
               elapsed=min(elapsed, 8.0) if stage == 'done' else elapsed)
    if stage != 'done':
        out['result'] = None
        out.pop('review_files', None)
    return out


@app.get('/api/config')
def config():
    return D['config']


@app.get('/api/health')
def health(live: int = 0):
    return {'ok': True} if live else {**D['health'], 'ok': True, 'mock': True}


@app.get('/api/etalons')
def list_etalons():
    return D['etalons']


# ---------- пакет: шапка, правка, удаление, возврат ----------

@app.get('/api/packages/{pid}')
def get_package(pid: str):
    p = _item(_pkg(pid))
    out = copy.deepcopy(D['package'])
    out.update(p)
    out.update(files=S['files'][pid], history=S['history'].get(pid, [])[-20:], checked_at=None, tabs=None)
    j = S['jobs'].get(p['job_id']) if p['job_id'] else None
    if j:
        stage, _ = _tick(p['job_id'])
        out['job'] = {'id': p['job_id'], 'stage': stage, 'error': None, 'mode': j['mode']}
        if stage == 'done':
            c = _counts(p['job_id'])
            out['checked_at'] = j['finished_at']
            out['tabs'] = {**D['package']['tabs'], 'document': c['errors'] + c['review']}
    else:
        out.pop('job', None)
    return out


class PackagePatch(BaseModel):
    title: str | None = None
    customer: str | None = None
    purchase_number: str | None = None
    object_type: str | None = None


@app.patch('/api/packages/{pid}')
def patch_package(pid: str, body: PackagePatch):
    p = _pkg(pid)
    fields = body.model_dump(exclude_unset=True)
    pn = fields.get('purchase_number')
    if pn and not (len(pn) == 19 and pn.isdigit()):
        raise HTTPException(400, 'Номер закупки — 19 цифр')
    p.update(fields, updated_at=_now())
    _log(pid, 'edited', **fields)
    return _item(p)


@app.delete('/api/packages/{pid}')
def remove_package(pid: str):
    _pkg(pid)
    del S['packages'][pid]
    return {'ok': True}


class ReturnBody(BaseModel):
    comment: str | None = None


@app.post('/api/packages/{pid}/return')
def return_package(pid: str, body: ReturnBody | None = None):
    p = _pkg(pid)
    p.update(status='returned', status_ru=STATUS_RU['returned'], updated_at=_now())
    _log(pid, 'returned', comment=body.comment if body else None)
    return _item(p)


# ---------- экран 02: документ и замечания ----------

@app.get('/api/jobs/{jid}/files')
def job_files(jid: str):
    _done(jid)
    per_file: dict[str, int] = {}
    for c in _cards(jid):
        if c['decision'] == 'open':
            for name in {w['file'] for w in c['what_written']}:
                per_file[name] = per_file.get(name, 0) + 1
    return {'files': [{**f, 'findings': per_file.get(f['name'], 0)} for f in copy.deepcopy(D['files']['files'])]}


@app.get('/api/jobs/{jid}/files/{name}/segments')
def job_segments(jid: str, name: str, section: str | None = None):
    _done(jid)
    if name not in D['segments']:
        raise HTTPException(404, 'Файл не найден в проверке')
    out = copy.deepcopy(D['segments'][name])
    dec = _dec(jid)
    for s in out['segments']:
        for m in s['marks']:
            m['decision'] = (dec.get(m['finding_id']) or {}).get('decision', 'open')
    if section:
        out['segments'] = [s for s in out['segments'] if s['section'] == section]
    return out


@app.get('/api/jobs/{jid}/findings')
def job_findings(jid: str, severity: str | None = None, file: str | None = None, decision: str | None = None):
    _done(jid)
    items = _cards(jid)
    if severity:
        items = [c for c in items if c['severity'] in set(severity.split(','))]
    if file:
        items = [c for c in items if file in {w['file'] for w in c['what_written']}]
    if decision:
        items = [c for c in items if c['decision'] in set(decision.split(','))]
    items.sort(key=lambda c: (c['decision'] != 'open', SEV_ORDER[c['severity']], c['n']))
    return {'items': items, 'total': len(items)}


class DecisionBody(BaseModel):
    decision: Literal['accepted', 'dismissed', 'open']
    comment: str | None = None


@app.post('/api/jobs/{jid}/findings/{fid}/decision')
def decide(jid: str, fid: str, body: DecisionBody):
    j = _done(jid)
    if fid not in {c['finding_id'] for c in D['findings']['items']}:
        raise HTTPException(404, 'Замечание не найдено')
    _dec(jid)[fid] = {'decision': body.decision, 'comment': body.comment, 'decided_at': _now()}
    _log(j['package_id'], 'decision', jid, finding_id=fid, decision=body.decision, comment=body.comment)
    p = S['packages'].get(j['package_id'])
    if p is None:
        raise HTTPException(404, 'Пакет не найден')
    if p['job_id'] == jid:
        _refresh(j['package_id'])
    return {'finding': next(c for c in _cards(jid) if c['finding_id'] == fid), 'package': _item(p)}


# ---------- экраны 03–05 ----------

@app.get('/api/jobs/{jid}/matrix')
def job_matrix(jid: str, only: Literal['diff', 'same', 'all'] = 'all'):
    _done(jid)
    m = copy.deepcopy(D['matrix'])
    if only != 'all':
        m['rows'] = [r for r in m['rows'] if (r['result']['tone'] == 'ok') == (only == 'same')]
    return m


@app.get('/api/jobs/{jid}/etalon')
def job_etalon(jid: str, etalon_id: str | None = None):
    _done(jid)
    if etalon_id and etalon_id != D['etalon']['etalon']['id']:
        raise HTTPException(404, 'Типовое ТЗ не найдено')
    return D['etalon']


@app.get('/api/jobs/{jid}/norms')
def job_norms(jid: str, status: str | None = None):
    _done(jid)
    n = copy.deepcopy(D['norms'])
    if status:
        allow = set(status.split(','))
        if 'bad' in allow:
            allow |= set(BAD_NORMS)
        n['items'] = [x for x in n['items'] if x['status'] in allow]
    return n


# ---------- экран 06: предпросмотр и выгрузки ----------

def _rows(jid: str, errors: int, review: int, dismissed: int) -> list[dict]:
    dec = _dec(jid)
    rows = []
    for r in copy.deepcopy(D['report_preview']['rows']):
        d = (dec.get(r['finding_id']) or {}).get('decision', 'open')
        if d == 'dismissed' and not dismissed:
            continue
        if r['severity'] == 'error' and not errors or r['severity'] != 'error' and not review:
            continue
        rows.append({**r, 'n': len(rows) + 1})
    return rows


@app.get('/api/jobs/{jid}/report/preview')
def report_preview(jid: str, errors: int = 1, review: int = 1, fixes: int = 1, dismissed: int = 0):
    j = _done(jid)
    p = S['packages'].get(j['package_id']) or {}
    header = {**D['report_preview']['header'], **{k: p.get(k) for k in ('title', 'purchase_number', 'customer') if p}}
    return {'header': header, 'rows': _rows(jid, errors, review, dismissed),
            'options': {'errors': bool(errors), 'review': bool(review), 'fixes': bool(fixes), 'dismissed': bool(dismissed)}}


def _docx(title: str, rows: list[dict]) -> bytes:
    from docx import Document
    d = Document()
    d.add_heading(title, 1)
    d.add_paragraph('Мок-сервер: настоящий файл строит бэкенд (reviser/api.py).')
    for r in rows:
        d.add_paragraph(f'{r["n"]}. {r["title"]} — {"; ".join(r["where"])}. {r["how_to_fix"]}')
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _attachment(data: bytes, filename: str, media: str) -> Response:
    from urllib.parse import quote
    return Response(data, media_type=media,
                    headers={'Content-Disposition': f"attachment; filename*=utf-8''{quote(filename)}"})


DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


@app.get('/api/jobs/{job_id}/report.docx')
def report(job_id: str, errors: int = 1, review: int = 1, fixes: int = 1, dismissed: int = 0):
    j = _done(job_id)
    title = S['packages'].get(j['package_id'], {}).get('title', 'пакет')
    return _attachment(_docx(f'Отчёт ревизора — {title}', _rows(job_id, errors, review, dismissed)),
                       f'Отчёт ревизора — {title}.docx', DOCX)


@app.get('/api/jobs/{job_id}/report.pdf')
def report_pdf(job_id: str, errors: int = 1, review: int = 1, fixes: int = 1, dismissed: int = 0):
    """Как в настоящем API: тот же .docx через LibreOffice; без LibreOffice — 503."""
    import tempfile

    from .ingest import soffice_convert
    j = _done(job_id)
    title = S['packages'].get(j['package_id'], {}).get('title', 'пакет')
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / 'report.docx'
        src.write_bytes(_docx(f'Отчёт ревизора — {title}', _rows(job_id, errors, review, dismissed)))
        try:
            pdf = soffice_convert(src, Path(tmp), 'pdf', timeout=120, isolated=True)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(503, f'LibreOffice не сконвертировал отчёт: {e}') from e
        if pdf is None:
            raise HTTPException(503, 'LibreOffice не установлен — PDF недоступен, скачайте .docx')
        data = pdf.read_bytes()
    return _attachment(data, f'Отчёт ревизора — {title}.pdf', 'application/pdf')


@app.get('/api/jobs/{job_id}/review/{name}')
def review_one(job_id: str, name: str, errors: int = 1, review: int = 1, fixes: int = 1, dismissed: int = 0):
    _done(job_id)
    if name not in D['job'].get('review_files', []):
        raise HTTPException(404, 'Файл не найден')
    short = next((f['short'] for f in D['files']['files'] if f['name'] == name), name)
    rows = [r for r in _rows(job_id, errors, review, dismissed) if any(w.startswith(short) for w in r['where'])]
    return _attachment(_docx(f'Рецензия: {name}', rows), name, DOCX)


@app.get('/api/jobs/{job_id}/review.zip')
def review_zip(job_id: str, errors: int = 1, review: int = 1, fixes: int = 1, dismissed: int = 0):
    j = _done(job_id)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name in D['job'].get('review_files', []):
            zf.writestr(name, _docx(f'Рецензия: {name}', _rows(job_id, errors, review, dismissed)))
    title = S['packages'].get(j['package_id'], {}).get('title', 'пакет')
    return _attachment(buf.getvalue(), f'Рецензия — {title}.zip', 'application/zip')


# ---------- экран 08 ----------

@app.get('/api/eis/stats')
def eis_stats(year: int | None = None, region: str | None = None, method: str | None = None,
              object: str | None = None):  # noqa: A002
    """Фильтры только возвращаются в ответе: цифры — один записанный срез (на макете они тоже пример)."""
    return {**D['eis_stats'], 'filters': {'year': year, 'region': region, 'method': method, 'object': object}}


_EIS_CHECK = {'state': 'idle'}


@app.post('/api/eis/check', status_code=202)
def eis_check_start(body: dict | None = None):
    """Мок фоновой проверки выгрузки: сразу «done» по записанному срезу."""
    _EIS_CHECK.clear()
    _EIS_CHECK.update(state='done', params=body or {}, total=D['eis_stats'].get('checked', 0),
                      checked=D['eis_stats'].get('checked', 0), failed=0, no_tz=0, cost_rub=0.0, current=None)
    return {**_EIS_CHECK, 'state': 'running'}


@app.get('/api/eis/check')
def eis_check_status():
    return dict(_EIS_CHECK)


@app.post('/api/eis/check/stop')
def eis_check_stop():
    return dict(_EIS_CHECK)


@app.get('/api/eis/notices')
def eis_notices(type: str | None = None, customer: str | None = None,  # noqa: A002
                year: int | None = None, region: str | None = None, method: str | None = None,
                object: str | None = None, page: int = Query(1, ge=1),  # noqa: A002
                per_page: int = Query(50, ge=1, le=200)):
    """Записанный список закупок; фильтры работают по нему в памяти, package_id — пакет мока с тем же номером."""
    items = [n for n in D['eis_notices']['items']
             if (not type or any(t['type'] == type for t in n['types']))
             and (not customer or n['customer'] == customer)
             and (not year or (n['published'] or '').endswith(f'.{year}'))
             and (not region or region in (n['customer'] or ''))
             and (not method or n['method'] == method)
             and (not object or object in (n['object'] or ''))]
    by_number = {p['purchase_number']: pid for pid, p in S['packages'].items() if p.get('purchase_number')}
    page_items = [{**n, 'package_id': by_number.get(n['reg_number'])}
                  for n in items[(page - 1) * per_page:page * per_page]]
    names = {t['type']: t['name'] for n in D['eis_notices']['items'] for t in n['types']}
    return {'items': page_items, 'total': len(items), 'page': page, 'per_page': per_page,
            'type': type, 'type_name': names.get(type, type) if type else None, 'customer': customer,
            'filters': {'year': year, 'region': region, 'method': method, 'object': object}}
