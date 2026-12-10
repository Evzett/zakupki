"""Бэкенд под экраны 01–07 (ZAKUP-95) и матрица со ссылками (ZAKUP-93) на синтетическом пакете «Хеты» без модели.

Приёмка по docs/backend-spec.md, раздел 7: загрузка → проверка → список → решения → матрица → НПА → выгрузки,
и перезапуск сервера не теряет пакет.
"""
from __future__ import annotations

import importlib.util
import io
import re
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reviser import store
from reviser.api import app

_spec = importlib.util.spec_from_file_location('e2e_case1', Path(__file__).parent / 'e2e' / 'test_case1.py')
case1 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(case1)


@pytest.fixture(scope='module')
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope='module')
def checked(client, tmp_path_factory):
    """Пакет загружен ZIP-архивом (с мусором внутри) и проверен в быстром режиме."""
    d = tmp_path_factory.mktemp('pkg')
    by_file: dict[str, list[tuple[str, str]]] = {}
    for e in case1.REQUIRED:
        for ev in e['evidence']:
            by_file.setdefault(ev['file'], []).append((ev.get('section') or e['title'], ev['quote']))
    paths = [case1._doc(d / (Path(n).stem + '.docx'), b) for n, b in by_file.items()]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        for p in paths:
            z.write(p, p.name)
        z.writestr('../../evil.exe', b'MZ')
        z.writestr('readme.txt', 'просто текст')
    up = client.post('/api/packages', files=[('files', ('Хета.zip', buf.getvalue(), 'application/zip'))])
    assert up.status_code == 200, up.text
    pkg = up.json()
    jid = client.post(f'/api/packages/{pkg["id"]}/check', json={'mode': 'quick'}).json()['job_id']
    t0 = time.monotonic()
    while True:
        j = client.get(f'/api/jobs/{jid}').json()
        if j['stage'] in ('done', 'failed'):
            break
        assert time.monotonic() - t0 < 120
        time.sleep(0.2)
    assert j['stage'] == 'done', j['error']
    return {'pkg': pkg, 'job': j, 'jid': jid, 'pid': pkg['id']}


def test_upload_reports_what_we_read(checked):
    files = {f['name']: f for f in checked['pkg']['files']}
    assert all(f['readable'] == 'ok' for n, f in files.items() if n.endswith('.docx'))
    assert files['evil.exe']['readable'] == 'unsupported'          # имя обезврежено, не молча выкинут
    assert files['readme.txt']['readable'] == 'unsupported'
    in_dir = store.package_dir(checked['pid']) / 'in'
    assert not (in_dir.parent.parent / 'evil.exe').exists() and not (in_dir / 'evil.exe').exists()


def test_steps_and_list(client, checked):
    steps = checked['job']['steps']
    assert [s['key'] for s in steps] == ['ingest', 'extract', 'check', 'report']
    assert all(s['state'] == 'done' for s in steps) and 'абзацев' in steps[0]['detail']
    items = client.get('/api/packages').json()['items']
    me = next(i for i in items if i['id'] == checked['pid'])
    assert me['status'] == 'has_errors' and me['counts']['errors'] >= 5
    assert client.get('/api/packages', params={'status': 'clean'}).json()['total'] == 0
    assert client.get('/api/packages', params={'q': me['title'][:5]}).json()['total'] >= 1
    s = client.get('/api/packages/summary').json()
    assert s['has_errors'] >= 1
    assert 'statuses' in client.get('/api/packages/filters').json()


def test_findings_cards_have_plain_text_and_sources(client, checked):
    items = client.get(f'/api/jobs/{checked["jid"]}/findings').json()['items']
    assert items and items[0]['severity'] == 'error'
    for f in items:
        assert f['title'] and f['kind_ru'] and f['what_written']
        assert f['sources'], f'у {f["finding_id"]} нет ни одной ссылки'
        assert any(s['kind'] == 'law' and '44-ФЗ' in s['title'] for s in f['sources'])
    f = items[0]
    seg_id, fname = f['what_written'][0]['segment_id'], f['what_written'][0]['file']
    segs = client.get(f'/api/jobs/{checked["jid"]}/files/{fname}/segments').json()['segments']
    hit = next(s for s in segs if s['segment_id'] == seg_id)
    assert any(m['finding_id'] == f['finding_id'] for m in hit['marks'])


def test_matrix_shows_required_mismatches(client, checked):
    """ZAKUP-93: каждое обязательное расхождение — строка матрицы с розовыми ячейками в двух файлах."""
    m = client.get(f'/api/jobs/{checked["jid"]}/matrix', params={'only': 'diff'}).json()
    findings = client.get(f'/api/jobs/{checked["jid"]}/findings').json()['items']
    in_rows = {fid for r in m['rows'] for fid in r['finding_ids']}
    solver_errors = {f['finding_id'] for f in findings if f['severity'] == 'error' and f['type'] not in ('norm_status',)}
    assert solver_errors <= in_rows
    assert m['counts']['diff'] >= 4
    for r in m['rows']:
        assert sum(bool(c and c['bad']) for c in r['cells']) >= 1
    days = [r for r in m['rows'] if r['result']['text'] == 'разные виды дней']
    assert days, 'срок ремонта: календарные против рабочих дней'


def test_decision_recounts_and_hides_from_word(client, checked):
    jid, pid = checked['jid'], checked['pid']
    before = client.get(f'/api/packages/{pid}').json()['counts']['errors']
    fid = client.get(f'/api/jobs/{jid}/findings', params={'severity': 'error'}).json()['items'][0]['finding_id']
    r = client.post(f'/api/jobs/{jid}/findings/{fid}/decision', json={'decision': 'dismissed', 'comment': 'не ошибка'})
    assert r.status_code == 200 and r.json()['package']['counts']['errors'] == before - 1
    rows = client.get(f'/api/jobs/{jid}/report/preview').json()['rows']
    assert fid not in {x['finding_id'] for x in rows}
    rows_all = client.get(f'/api/jobs/{jid}/report/preview', params={'dismissed': 1}).json()['rows']
    assert fid in {x['finding_id'] for x in rows_all}
    z = client.get(f'/api/jobs/{jid}/review.zip')
    assert z.status_code == 200 and 'attachment' in z.headers['content-disposition']
    with zipfile.ZipFile(io.BytesIO(z.content)) as zf:
        comments = ''.join(zipfile.ZipFile(io.BytesIO(zf.read(n))).read('word/comments.xml').decode('utf-8')
                           for n in zf.namelist())
    assert 'Основание:' in comments and '44-ФЗ' in comments
    client.post(f'/api/jobs/{jid}/findings/{fid}/decision', json={'decision': 'open'})


def test_norms_and_report(client, checked):
    n = client.get(f'/api/jobs/{checked["jid"]}/norms').json()
    assert set(n['counts']) >= {'total', 'bad', 'not_found', 'active'}
    r = client.get(f'/api/jobs/{checked["jid"]}/report.docx')
    assert r.status_code == 200 and r.content[:2] == b'PK'
    from docx import Document
    title = client.get(f'/api/packages/{checked["pid"]}').json()['title']
    assert Document(io.BytesIO(r.content)).paragraphs[1].text == title   # шапка отчёта — из пакета


def test_report_pdf(client, checked):
    from reviser.ingest import find_soffice, have_msword
    r = client.get(f'/api/jobs/{checked["jid"]}/report.pdf')
    if not find_soffice() and not have_msword():      # на Windows без LibreOffice PDF делает MS Word
        assert r.status_code == 503 and 'LibreOffice' in r.json()['detail']
        return
    assert r.status_code == 200, r.text
    assert r.content[:5] == b'%PDF-' and r.headers['content-type'] == 'application/pdf'
    assert '.pdf' in r.headers['content-disposition']


def test_return_and_patch(client, checked):
    pid = checked['pid']
    assert client.post(f'/api/packages/{pid}/return', json={'comment': 'на доработку'}).json()['status'] == 'returned'
    p = client.patch(f'/api/packages/{pid}', json={'title': 'Котельная и ЛОС, пос. Хета'}).json()
    assert p['title'] == 'Котельная и ЛОС, пос. Хета' and p['status'] == 'returned'
    assert client.patch(f'/api/packages/{pid}', json={'purchase_number': '123'}).status_code == 400
    assert client.patch(f'/api/packages/{pid}', json={'title': '  '}).status_code == 400
    p = client.patch(f'/api/packages/{pid}', json={'purchase_number': '№ 0119200000126004512 ',
                                                   'customer': ' КГКУ «УКС» '}).json()
    assert p['purchase_number'] == '0119200000126004512' and p['customer'] == 'КГКУ «УКС»'
    assert client.patch(f'/api/packages/{pid}', json={'customer': ''}).json()['customer'] is None
    listed = client.get('/api/packages', params={'q': '0119200000126004512'}).json()['items']
    assert [x['title'] for x in listed] == ['Котельная и ЛОС, пос. Хета']
    history = client.get(f'/api/packages/{pid}').json()['history']
    assert {'uploaded', 'check_started', 'check_done', 'returned', 'edited'} <= {e['kind'] for e in history}
    edits = [e['payload'] for e in history if e['kind'] == 'edited']
    assert edits[-1] == {'customer': {'old': 'КГКУ «УКС»', 'new': None}}


def test_restart_marks_interrupted_jobs_failed(checked):
    job = store.create_job(checked['pid'], 'quick', None, None)
    store.update_job(job['id'], stage='extract')
    assert store.recover_interrupted() >= 1
    j = store.get_job(job['id'])
    assert j['stage'] == 'failed' and 'перезапуск' in j['error']


def test_meta_detection():
    from reviser.packages import detect_meta
    m = detect_meta('Извещение № 0119200000126004512. Заказчик: КГКУ «УКС», г. Красноярск. Котельная на угле.')
    assert m['purchase_number'] == '0119200000126004512'
    assert m['customer'].startswith('КГКУ «УКС»')
    assert m['object_type'] == 'котельная'
    assert re.fullmatch(r'\d{19}', m['purchase_number'])
