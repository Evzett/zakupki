"""API пакетов под экраны 01–07 (docs/backend-spec.md, разделы 3–4, ZAKUP-95).

Пакет — файлы одной закупки; проверка (job) — один запуск конвейера по пакету. Хранение — reviser/store.py,
данные вкладок — reviser/views.py.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import threading
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import store, views
from .config import ROOT

router = APIRouter(prefix='/api')

READABLE = {'.docx', '.doc', '.pdf'}
ACCEPTED = READABLE | {'.rtf', '.txt', '.zip'}
MAX_FILE = 50 * 1024 * 1024
MAX_FILES = 30
MAX_UNZIPPED = 200 * 1024 * 1024
WORKERS = threading.BoundedSemaphore(int(os.environ.get('REVISER_WORKERS', '2')))
ETALON_DIR = ROOT / 'data' / 'etalons'

STEPS = [('ingest', 'Разбор файлов'), ('extract', 'Поиск требований'),
         ('check', 'Сверка между файлами и с НПА'), ('report', 'Готовим Word с замечаниями')]
STAGE_STEP = {'queued': -1, 'ingest': 0, 'extract': 1, 'check': 2, 'fixes': 2, 'report': 3, 'done': 4, 'failed': -2}

STATUS_RU = {'new': 'Не проверялся', 'checking': 'Проверяется', 'has_errors': 'Есть ошибки',
             'review': 'Нужно проверить', 'clean': 'Без ошибок', 'returned': 'Возвращён заказчику',
             'failed': 'Ошибка проверки'}


# ---------- что прочитаем (экран 07, шаг 1) ----------

def _pdf_info(p: Path) -> tuple[int, int]:
    import pymupdf

    from .ingest import _pdf_page_is_text
    with pymupdf.open(str(p)) as doc:
        return sum(_pdf_page_is_text(pg.get_text('blocks')) for pg in doc), doc.page_count


def readable(p: Path) -> dict:
    suf, size = p.suffix.lower(), p.stat().st_size
    info = {'name': p.name, 'size': size}
    if suf == '.docx':
        return {**info, 'readable': 'ok', 'note': 'прочитаем'}
    if suf == '.doc':
        return {**info, 'readable': 'convert', 'note': 'старый формат — переведём в DOCX'}
    if suf == '.pdf':
        try:
            text, total = _pdf_info(p)
        except Exception:  # noqa: BLE001
            return {**info, 'readable': 'unsupported', 'note': 'PDF не открывается — файл повреждён или защищён'}
        if not text:
            return {**info, 'readable': 'scan', 'note': 'скан или чертёж — текст не распознать'}
        note = 'прочитаем' if text == total else f'прочитаем {text} из {total} стр., остальные — чертежи или сканы'
        return {**info, 'readable': 'ok', 'note': note, 'pages': total}
    return {**info, 'readable': 'unsupported', 'note': f'формат {suf or "без расширения"} не читаем — сохраните в DOCX или PDF'}


def _safe_name(name: str) -> str:
    name = Path(name.replace('\\', '/')).name.strip()
    return re.sub(r'[<>:"|?*\x00-\x1f]', '_', name) or 'file'


def _zip_name(info: zipfile.ZipInfo) -> str:
    if info.flag_bits & 0x800:          # имя уже в UTF-8
        return info.filename
    try:
        return info.filename.encode('cp437').decode('cp866')   # архивы из Windows и ЕИС
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename


def _save(dst_dir: Path, name: str, data: bytes, rejected: list[dict]) -> Path | None:
    name = _safe_name(name)
    suf = Path(name).suffix.lower()
    if suf not in ACCEPTED - {'.zip'}:
        rejected.append({'name': name, 'size': len(data), 'readable': 'unsupported',
                         'note': f'формат {suf or "без расширения"} не принимаем: нужны .docx, .doc, .pdf'})
        return None
    if len(data) > MAX_FILE:
        rejected.append({'name': name, 'size': len(data), 'readable': 'unsupported', 'note': 'файл больше 50 МБ'})
        return None
    p = dst_dir / name
    p.write_bytes(data)
    return p


def accept_files(dst_dir: Path, uploads: list[tuple[str, bytes]]) -> tuple[list[Path], list[dict]]:
    """Сохранить загрузку: ZIP распаковать, имена обезвредить, лимиты проверить. Отказы — в ответ, не молча."""
    saved, rejected = [], []
    for name, data in uploads:
        if Path(name).suffix.lower() == '.zip':
            try:
                zf = zipfile.ZipFile(io.BytesIO(data))
            except zipfile.BadZipFile:
                rejected.append({'name': _safe_name(name), 'size': len(data), 'readable': 'unsupported',
                                 'note': 'архив повреждён'})
                continue
            total = sum(i.file_size for i in zf.infolist())
            if total > MAX_UNZIPPED:
                rejected.append({'name': _safe_name(name), 'size': len(data), 'readable': 'unsupported',
                                 'note': 'после распаковки больше 200 МБ'})
                continue
            for info in zf.infolist():
                if not info.is_dir():
                    p = _save(dst_dir, _zip_name(info), zf.read(info), rejected)
                    if p:
                        saved.append(p)
            continue
        p = _save(dst_dir, name, data, rejected)
        if p:
            saved.append(p)
    return saved, rejected


# ---------- реквизиты пакета из текста ----------

PURCHASE = re.compile(r'(?<!\d)0\d{18}(?!\d)')
CUSTOMER = re.compile(r'(?:Государственный\s+|Муниципальный\s+)?[Зз]аказчик\s*[:\-–—]\s*([^\n]{3,160})')
OBJECTS = [('котельн', 'котельная'), ('школ', 'школа'), ('детск\\w* сад', 'детский сад'),
           ('очистн\\w* сооруж|\\bЛОС\\b', 'очистные сооружения'), ('больниц|поликлиник', 'больница'),
           ('автомобильн\\w* дорог|\\bдорог[аи]\\b', 'дорога'), ('водопровод|водоснабжен', 'водоснабжение')]


def quick_text(paths: list[Path], limit: int = 200_000) -> str:
    parts = []
    for p in paths:
        try:
            if p.suffix.lower() == '.docx':
                from docx import Document
                d = Document(str(p))
                parts += [x.text for x in d.paragraphs]
                for t in d.tables:
                    parts += [c.text for row in t.rows for c in row.cells]
            elif p.suffix.lower() == '.pdf':
                import pymupdf
                with pymupdf.open(str(p)) as doc:
                    parts += [pg.get_text() for pg in doc]
        except Exception:  # noqa: BLE001
            continue
        if sum(map(len, parts)) > limit:
            break
    return '\n'.join(parts)[:limit]


def _clean_customer(s: str) -> str:
    s = re.split(r'(?<=[»")])\s*[,.;]|\.\s|;|\s{2,}|\t', s.strip())[0]
    return s.strip(' ,.;:«')[:120] if len(s) > 2 else ''


def detect_meta(text: str, title: str = '') -> dict:
    meta = {}
    m = PURCHASE.search(text)
    if m:
        meta['purchase_number'] = m.group(0)
    m = CUSTOMER.search(text)
    if m and _clean_customer(m.group(1)):
        meta['customer'] = _clean_customer(m.group(1))
    best = None
    for pat, label in OBJECTS:
        n = len(re.findall(pat, title, re.I)) * 100 + len(re.findall(pat, text, re.I))
        if n and (best is None or n > best[0]):
            best = (n, label)
    if best:
        meta['object_type'] = best[1]
    return meta


def etalons() -> list[dict]:
    out = []
    for p in sorted(ETALON_DIR.glob('*.json')):
        try:
            d = json.loads(p.read_text(encoding='utf-8'))
        except ValueError:
            continue
        t = d.get('title', p.stem)
        obj = next((label for pat, label in OBJECTS if re.search(pat, t, re.I)), None)
        out.append({'id': d.get('etalon_id', p.stem), 'title': t, 'object_type': obj})
    return out


def suggest_etalon(object_type: str | None) -> str | None:
    return next((e['id'] for e in etalons() if object_type and e['object_type'] == object_type), None)


def _title_from(paths: list[Path]) -> str:
    names = sorted(paths, key=lambda p: (not re.search(r'описание объекта', p.name, re.I), p.name))
    return names[0].stem if names else 'Новый пакет'


# ---------- запуск проверки ----------

def steps(stage: str, live: dict, result: dict | None = None) -> list[dict]:
    """Шаги для экрана 07. При ошибке — шаг, на котором упали, в состоянии failed."""
    failed = stage == 'failed'
    cur = STAGE_STEP.get(live.get('_stage', 'ingest') if failed else stage, -1)
    detail = {}
    if 'segments' in live:
        detail['ingest'] = f'{live.get("files", 0)} файлов, {live["segments"]} абзацев'
    if result is not None:
        detail['extract'] = f'{len(result.get("requirements", []))} требований с числами'
        detail['check'] = f'{len(result.get("findings", []))} замечаний, {len(result.get("norms", []))} НПА'
        detail['report'] = 'готово'
    elif 'segments_to_llm' in live:
        detail['extract'] = f'{live["segments_to_llm"]} фрагментов с числами'
    out = []
    for i, (key, title) in enumerate(STEPS):
        state = 'done' if i < cur else ('failed' if failed else 'now') if i == cur else 'wait'
        out.append({'key': key, 'title': title, 'state': state, **({'detail': detail[key]} if key in detail else {})})
    return out


def _input_files(pid: str) -> list[Path]:
    d = store.package_dir(pid) / 'in'
    return sorted(p for p in d.iterdir() if p.is_file() and p.suffix.lower() in READABLE) if d.is_dir() else []


def refresh_package(pid: str) -> dict:
    """Пересчитать счётчики и статус по последней проверке и решениям (после проверки и каждого решения)."""
    pkg = store.get_package(pid)
    job = store.get_job(pkg['last_job_id']) if pkg and pkg['last_job_id'] else None
    if not job or not job['result_path']:
        return pkg
    ld = views.load(Path(job['result_path']).parent)
    c = views.counts(ld.result, store.decisions(job['id']))
    status = pkg['status'] if pkg['status'] == 'returned' else views.package_status(c)
    return store.update_package(pid, status=status, errors_count=c['errors'], review_count=c['review'],
                                scans_count=c['scans'], norms_bad_count=c['norms_bad'])


def start_check(pid: str, mode: str = 'full', model: str | None = None, etalon_id: str | None = None) -> str:
    from .pipeline import run

    paths = _input_files(pid)
    if not paths:
        raise HTTPException(400, 'В пакете нет файлов, которые можно проверить: нужны .docx, .doc или .pdf')
    job = store.create_job(pid, mode, model, etalon_id)
    jid = job['id']
    out = store.job_dir(pid, jid) / 'out'
    live: dict = {}
    store.update_job(jid, progress=steps('queued', live))
    store.log('check_started', pid, jid, mode=mode, model=model)

    def on_stage(stage: str) -> None:
        live['_stage'] = stage
        store.update_job(jid, stage=stage, progress=steps(stage, live))

    def work() -> None:
        with WORKERS:
            try:
                res = run(paths, out, model=model or None, use_llm=(mode == 'full'), progress=on_stage, live=live)
                res.job_id = jid
                (out / 'result.json').write_text(res.model_dump_json(indent=2), encoding='utf-8')
                cost = float((res.stats.get('llm') or {}).get('cost_rub') or 0)
                store.update_job(jid, result_path=str(out / 'result.json'), cost_rub=cost)
                pkg = store.get_package(pid)
                if pkg['status'] == 'returned':
                    store.update_package(pid, status='checking')   # повторная проверка снимает «возвращён»
                ld = views.load(out)
                meta = detect_meta('\n'.join(s.text for s in ld.segments), pkg['title'])
                fill = {k: v for k, v in meta.items() if not pkg.get(k)}
                store.update_package(pid, files_count=len(res.files), **fill)
                refresh_package(pid)
                # «готово» — последним: фронт, увидев done, сразу получает пересчитанный пакет
                store.update_job(jid, stage='done', finished_at=store.now(), progress=steps('done', live, res.model_dump()))
                store.log('check_done', pid, jid, findings=len(res.findings), seconds=res.stats.get('seconds_total'))
            except Exception as exc:  # noqa: BLE001
                store.update_job(jid, stage='failed', error=f'{type(exc).__name__}: {exc}', finished_at=store.now(),
                                 progress=steps('failed', live))
                store.update_package(pid, status='failed')
                store.log('check_failed', pid, jid, error=str(exc)[:300])

    threading.Thread(target=work, daemon=True).start()
    return jid


# ---------- вспомогательное ----------

def _pkg(pid: str) -> dict:
    p = store.get_package(pid)
    if not p:
        raise HTTPException(404, 'Пакет не найден')
    return p


def _job(jid: str) -> dict:
    j = store.get_job(jid)
    if not j:
        raise HTTPException(404, 'Проверка не найдена')
    return j


def _done(jid: str) -> tuple[dict, views.Loaded]:
    j = _job(jid)
    if j['stage'] != 'done' or not j['result_path']:
        raise HTTPException(409, f'Проверка ещё не готова: {j["stage"]}' if j['stage'] != 'failed'
                            else f'Проверка завершилась ошибкой: {j["error"]}')
    return j, views.load(Path(j['result_path']).parent)


def package_item(p: dict) -> dict:
    progress = None
    if p['status'] == 'checking' and p['last_job_id']:
        j = store.get_job(p['last_job_id'])
        if j:
            idx = STAGE_STEP.get(j['stage'], -1)
            title = STEPS[idx][1] if 0 <= idx < len(STEPS) else 'В очереди'
            progress = {'step': title, 'percent': max(0, idx) * 25, 'stage': j['stage']}
    return {'id': p['id'], 'title': p['title'], 'purchase_number': p['purchase_number'], 'customer': p['customer'],
            'object_type': p['object_type'], 'files_count': p['files_count'] or len(_input_files(p['id'])),
            'status': p['status'], 'status_ru': STATUS_RU.get(p['status'], p['status']),
            'counts': {'errors': p['errors_count'], 'review': p['review_count'], 'scans': p['scans_count'],
                       'norms_bad': p['norms_bad_count']},
            'progress': progress, 'job_id': p['last_job_id'], 'created_at': p['created_at'], 'updated_at': p['updated_at']}


def _files_state(pid: str) -> list[dict]:
    d = store.package_dir(pid) / 'in'
    return [readable(p) for p in sorted(d.iterdir()) if p.is_file()] if d.is_dir() else []


# ---------- экран 01: список пакетов ----------

PERIODS = {'today': timedelta(days=1), 'week': timedelta(days=7), 'month': timedelta(days=31)}
SORTS = {'created_at': 'created_at', 'updated_at': 'updated_at', 'title': 'title', 'status': 'status',
         'errors': 'errors_count'}


@router.get('/packages')
def list_packages(status: str | None = None, customer: str | None = None, object: str | None = None,  # noqa: A002
                  period: str = 'all', q: str | None = None, sort: str = '-created_at',
                  page: int = Query(1, ge=1), per_page: int = Query(20, ge=1, le=200)):
    where, args = [], []
    if status:
        st = [s for s in status.split(',') if s]
        where.append(f'status IN ({",".join("?" * len(st))})')
        args += st
    if customer:
        where.append('customer = ?')
        args.append(customer)
    if object:
        where.append('object_type = ?')
        args.append(object)
    if period in PERIODS:
        where.append('created_at >= ?')
        args.append((datetime.now().astimezone() - PERIODS[period]).isoformat(timespec='seconds'))
    if q:
        where.append('(title LIKE ? OR purchase_number LIKE ? OR customer LIKE ?)')
        args += [f'%{q}%'] * 3
    col = SORTS.get(sort.lstrip('-'), 'created_at')
    order = f'{col} {"DESC" if sort.startswith("-") else "ASC"}'
    w = f'WHERE {" AND ".join(where)}' if where else ''
    total = store.one(f'SELECT COUNT(*) n FROM packages {w}', tuple(args))['n']
    rows = store.query(f'SELECT * FROM packages {w} ORDER BY {order} LIMIT ? OFFSET ?',
                       (*args, per_page, (page - 1) * per_page))
    return {'items': [package_item(p) for p in rows], 'total': total, 'page': page, 'per_page': per_page}


@router.get('/packages/summary')
def packages_summary():
    week = (datetime.now().astimezone() - timedelta(days=7)).isoformat(timespec='seconds')
    q = lambda sql, a=(): store.one(sql, a)['n'] or 0  # noqa: E731
    return {'has_errors': q("SELECT COUNT(*) n FROM packages WHERE status='has_errors'"),
            'checking': q("SELECT COUNT(*) n FROM packages WHERE status='checking'"),
            'clean_week': q("SELECT COUNT(*) n FROM packages WHERE status='clean' AND updated_at >= ?", (week,)),
            'norms_bad_packages': q('SELECT COUNT(*) n FROM packages WHERE norms_bad_count > 0'),
            'norms_bad': q('SELECT SUM(norms_bad_count) n FROM packages'),
            'total': q('SELECT COUNT(*) n FROM packages')}


@router.get('/packages/filters')
def packages_filters():
    col = lambda c: [r[c] for r in store.query(f'SELECT DISTINCT {c} FROM packages WHERE {c} IS NOT NULL ORDER BY {c}')]  # noqa: E731
    present = set(col('status'))
    return {'customers': col('customer'), 'objects': col('object_type'),
            'statuses': [{'id': k, 'label': v} for k, v in STATUS_RU.items() if k in present]}


# ---------- экран 07: новая проверка ----------

@router.post('/packages')
async def create_package(files: list[UploadFile] = File(...), title: str | None = None):
    uploads = [(f.filename or 'file', await f.read()) for f in files]
    pkg = store.create_package('Новый пакет')
    saved, rejected = accept_files(store.package_dir(pkg['id']) / 'in', uploads)
    if len(saved) > MAX_FILES:
        store.delete_package(pkg['id'])
        shutil.rmtree(store.package_dir(pkg['id']), ignore_errors=True)
        raise HTTPException(400, f'В пакете {len(saved)} файлов, можно не больше {MAX_FILES}')
    meta = detect_meta(quick_text(saved), ' '.join(p.name for p in saved))
    pkg = store.update_package(pkg['id'], title=title or _title_from(saved), files_count=len(saved), **meta)
    store.log('uploaded', pkg['id'], files=[p.name for p in saved], rejected=[r['name'] for r in rejected])
    return {'id': pkg['id'], 'title': pkg['title'], 'purchase_number': pkg['purchase_number'],
            'customer': pkg['customer'], 'object_type': pkg['object_type'],
            'files': [readable(p) for p in saved] + rejected,
            'suggested_etalon': suggest_etalon(pkg['object_type'])}


@router.post('/packages/{pid}/files')
async def add_files(pid: str, files: list[UploadFile] = File(...)):
    _pkg(pid)
    d = store.package_dir(pid) / 'in'
    saved, rejected = accept_files(d, [(f.filename or 'file', await f.read()) for f in files])
    if sum(1 for p in d.iterdir() if p.is_file()) > MAX_FILES:
        for p in saved:
            p.unlink(missing_ok=True)
        raise HTTPException(400, f'В пакете можно не больше {MAX_FILES} файлов')
    store.update_package(pid, files_count=len(_input_files(pid)))
    store.log('files_added', pid, files=[p.name for p in saved])
    return {'files': _files_state(pid) + rejected}


@router.delete('/packages/{pid}/files/{name}')
def delete_file(pid: str, name: str):
    _pkg(pid)
    p = store.package_dir(pid) / 'in' / _safe_name(name)
    if not p.is_file():
        raise HTTPException(404, 'Файл не найден')
    p.unlink()
    store.update_package(pid, files_count=len(_input_files(pid)))
    store.log('file_removed', pid, file=p.name)
    return {'files': _files_state(pid)}


class CheckBody(BaseModel):
    mode: Literal['full', 'quick'] = 'full'
    model: str | None = None
    etalon_id: str | None = None


@router.post('/packages/{pid}/check')
def check_package(pid: str, body: CheckBody | None = None):
    _pkg(pid)
    body = body or CheckBody()
    return {'job_id': start_check(pid, body.mode, body.model, body.etalon_id)}


@router.get('/etalons')
def list_etalons():
    return etalons()


# ---------- пакет: шапка, правка, удаление, возврат ----------

@router.get('/packages/{pid}')
def get_package(pid: str):
    p = _pkg(pid)
    out = package_item(p)
    out.update(checked_at=None, tabs=None, files=_files_state(pid), history=store.events(pid)[-20:])
    job = store.get_job(p['last_job_id']) if p['last_job_id'] else None
    if job and job['stage'] == 'done':
        ld = views.load(Path(job['result_path']).parent)
        dec = store.decisions(job['id'])
        c = views.counts(ld.result, dec)
        m = views.matrix(ld)
        out.update(checked_at=job['finished_at'], files_count=len(ld.result.files),
                   tabs={'document': c['errors'] + c['review'], 'matrix': m['counts']['diff'],
                         'etalon': None, 'norms': c['norms_bad']})
    if job:
        out['job'] = {'id': job['id'], 'stage': job['stage'], 'error': job['error'], 'mode': job['mode']}
    return out


class PackagePatch(BaseModel):
    title: str | None = None
    customer: str | None = None
    purchase_number: str | None = None
    object_type: str | None = None


@router.patch('/packages/{pid}')
def patch_package(pid: str, body: PackagePatch):
    _pkg(pid)
    fields = body.model_dump(exclude_unset=True)
    if fields.get('purchase_number') and not re.fullmatch(r'\d{19}', fields['purchase_number']):
        raise HTTPException(400, 'Номер закупки — 19 цифр')
    store.log('edited', pid, **fields)
    return package_item(store.update_package(pid, **fields))


@router.delete('/packages/{pid}')
def remove_package(pid: str):
    _pkg(pid)
    store.delete_package(pid)
    shutil.rmtree(store.package_dir(pid), ignore_errors=True)
    return {'ok': True}


class ReturnBody(BaseModel):
    comment: str | None = None


@router.post('/packages/{pid}/return')
def return_package(pid: str, body: ReturnBody | None = None):
    _pkg(pid)
    store.log('returned', pid, comment=(body.comment if body else None))
    return package_item(store.update_package(pid, status='returned'))


# ---------- экран 02: документ и замечания ----------

@router.get('/jobs/{jid}/files')
def job_files(jid: str):
    j, ld = _done(jid)
    return {'files': views.files(ld, store.decisions(jid))}


@router.get('/jobs/{jid}/files/{name}/segments')
def job_segments(jid: str, name: str, section: str | None = None):
    j, ld = _done(jid)
    try:
        return views.segments(ld, name, store.decisions(jid), section)
    except KeyError:
        raise HTTPException(404, 'Файл не найден в проверке') from None


@router.get('/jobs/{jid}/findings')
def job_findings(jid: str, severity: str | None = None, file: str | None = None, decision: str | None = None):
    j, ld = _done(jid)
    items = views.findings(ld, store.decisions(jid), severity, file, decision)
    return {'items': items, 'total': len(items)}


class DecisionBody(BaseModel):
    decision: Literal['accepted', 'dismissed', 'open']
    comment: str | None = None


@router.post('/jobs/{jid}/findings/{fid}/decision')
def decide(jid: str, fid: str, body: DecisionBody):
    j, ld = _done(jid)
    f = next((x for x in ld.result.findings if x.finding_id == fid), None)
    if not f:
        raise HTTPException(404, 'Замечание не найдено')
    store.set_decision(jid, fid, body.decision, body.comment)
    store.log('decision', j['package_id'], jid, finding_id=fid, decision=body.decision, comment=body.comment)
    pkg = store.get_package(j['package_id'])
    if pkg['last_job_id'] == jid:
        pkg = refresh_package(j['package_id'])
    return {'finding': views.finding_card(ld, f, ld.result.findings.index(f) + 1, store.decisions(jid)),
            'package': package_item(pkg)}


# ---------- экран 03 и 05 ----------

@router.get('/jobs/{jid}/matrix')
def job_matrix(jid: str, only: Literal['diff', 'same', 'all'] = 'all'):
    return views.matrix(_done(jid)[1], only)


@router.get('/jobs/{jid}/norms')
def job_norms(jid: str, status: str | None = None):
    return views.norms(_done(jid)[1], status)


# ---------- экран 06: предпросмотр и выгрузки ----------

def _opt(errors: int, review: int, fixes: int, dismissed: int) -> views.ExportOptions:
    return views.ExportOptions(bool(errors), bool(review), bool(fixes), bool(dismissed))


@router.get('/jobs/{jid}/report/preview')
def report_preview(jid: str, errors: int = 1, review: int = 1, fixes: int = 1, dismissed: int = 0):
    j, ld = _done(jid)
    return views.preview(ld, _pkg(j['package_id']), store.decisions(jid), _opt(errors, review, fixes, dismissed))


def export_dir(jid: str, errors: int = 1, review: int = 1, fixes: int = 1, dismissed: int = 0) -> tuple[dict, Path]:
    j, ld = _done(jid)
    return j, views.export(ld, store.decisions(jid), _opt(errors, review, fixes, dismissed))


def _fname(s: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', ' ', s).strip()[:80] or 'пакет'


def report_response(jid: str, **opt) -> FileResponse:
    j, d = export_dir(jid, **opt)
    title = _pkg(j['package_id'])['title']
    store.log('download', j['package_id'], jid, what='report.docx', **opt)
    return FileResponse(d / 'report.docx', filename=f'Отчёт ревизора — {_fname(title)}.docx')


def review_zip_response(jid: str, **opt) -> FileResponse:
    j, d = export_dir(jid, **opt)
    title = _pkg(j['package_id'])['title']
    z = d / 'review.zip'
    if not z.exists():
        with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED) as zf:
            for f in sorted((d / 'review').glob('*.docx')):
                zf.write(f, f.name)
    store.log('download', j['package_id'], jid, what='review.zip', **opt)
    return FileResponse(z, filename=f'Рецензия — {_fname(title)}.zip')
