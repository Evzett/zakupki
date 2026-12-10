"""Мок-API для фронта (ZAKUP-98): каждая ручка отвечает, фильтры и решения работают в памяти, пути совпадают
с настоящим API и ТЗ на бэкенд (docs/backend-spec.md, 4.1–4.9) — чтобы мок и бэкенд не разъехались."""
from __future__ import annotations

import io
import re
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from reviser import mock_api

PID, JID = 'a1b2c3d4e5f6', 'j0b000000001'

# Ручки из ТЗ 4.1–4.10 (метод, путь). P2 — POST /api/eis/refresh и GET /api/norms — к демо не делаем.
SPEC = {
    ('GET', '/api/packages'), ('GET', '/api/packages/summary'), ('GET', '/api/packages/filters'),
    ('PATCH', '/api/packages/{}'), ('DELETE', '/api/packages/{}'),
    ('POST', '/api/packages'), ('POST', '/api/packages/{}/files'), ('DELETE', '/api/packages/{}/files/{}'),
    ('POST', '/api/packages/{}/check'), ('GET', '/api/config'), ('GET', '/api/jobs/{}'),
    ('GET', '/api/packages/{}'), ('POST', '/api/packages/{}/return'),
    ('GET', '/api/jobs/{}/files'), ('GET', '/api/jobs/{}/files/{}/segments'), ('GET', '/api/jobs/{}/findings'),
    ('POST', '/api/jobs/{}/findings/{}/decision'), ('GET', '/api/jobs/{}/matrix'),
    ('GET', '/api/etalons'), ('GET', '/api/jobs/{}/etalon'), ('GET', '/api/jobs/{}/norms'),
    ('GET', '/api/jobs/{}/report/preview'), ('GET', '/api/jobs/{}/review.zip'), ('GET', '/api/jobs/{}/report.docx'),
    ('GET', '/api/jobs/{}/report.pdf'),
    ('GET', '/api/eis/stats'), ('GET', '/api/eis/notices'), ('GET', '/api/health'),
}
# Есть в ТЗ и в моке, но ещё нет в настоящем API. Когда ручку сделают — тест упадёт: убрать её отсюда.
NOT_IN_REAL_YET = {('GET', '/api/jobs/{}/etalon')}   # ZAKUP-94, сверка с типовым ТЗ


def _paths(app) -> set[tuple[str, str]]:
    """(метод, путь) всех ручек /api по схеме OpenAPI; имена параметров не важны: {job_id} = {jid}."""
    return {(m.upper(), re.sub(r'\{[^}]+\}', '{}', path)) for path, ops in app.openapi()['paths'].items()
            if path.startswith('/api') for m in ops}


@pytest.fixture
def c():
    mock_api.reset()
    with TestClient(mock_api.app) as client:
        yield client


def test_paths_match_real_api_and_spec():
    from reviser.api import app as real
    mock, real_paths = _paths(mock_api.app), _paths(real)
    assert mock - real_paths == NOT_IN_REAL_YET, 'в моке есть ручка, которой нет в настоящем API'
    assert real_paths - mock == set(), 'в настоящем API есть ручка, которой нет в моке'
    assert SPEC <= mock, f'нет ручек из ТЗ: {SPEC - mock}'


def test_every_endpoint_answers(c):
    name = c.get(f'/api/jobs/{JID}/files').json()['files'][0]['name']
    gets = ['/api/packages', '/api/packages/summary', '/api/packages/filters', f'/api/packages/{PID}',
            f'/api/jobs/{JID}', f'/api/jobs/{JID}/files', f'/api/jobs/{JID}/files/{name}/segments',
            f'/api/jobs/{JID}/findings', f'/api/jobs/{JID}/matrix', f'/api/jobs/{JID}/etalon', f'/api/jobs/{JID}/norms',
            f'/api/jobs/{JID}/report/preview', f'/api/jobs/{JID}/report.docx', f'/api/jobs/{JID}/review.zip',
            f'/api/jobs/{JID}/review/{name}', '/api/config', '/api/health', '/api/etalons', '/api/eis/stats',
            '/api/eis/notices']
    for url in gets:
        r = c.get(url)
        assert r.status_code == 200, (url, r.text)
    up = c.post('/api/packages', files=[('files', ('ТЗ.docx', b'x'))])
    assert up.status_code == 200 and len(up.json()['files']) == 6
    assert [f['readable'] for f in up.json()['files']].count('scan') == 2
    pid = up.json()['id']
    assert c.post(f'/api/packages/{pid}/files', files=[('files', ('Прил. 4.docx', b'x'))]).status_code == 200
    assert c.delete(f'/api/packages/{pid}/files/Прил. 4.docx').status_code == 200
    assert c.patch(f'/api/packages/{pid}', json={'title': 'Новый'}).json()['title'] == 'Новый'
    assert c.post(f'/api/packages/{pid}/check', json={'mode': 'quick'}).status_code == 200
    assert c.post(f'/api/packages/{PID}/return', json={'comment': 'на доработку'}).json()['status'] == 'returned'
    assert c.post('/api/jobs', files=[('files', ('ТЗ.docx', b'x'))]).status_code == 200
    assert c.post('/api/demo').status_code == 200
    assert c.delete(f'/api/packages/{pid}').status_code == 200
    assert c.get(f'/api/packages/{pid}').status_code == 404


def test_list_filters(c):
    items = c.get('/api/packages').json()['items']
    assert len(items) == 5 and {i['status'] for i in items} >= {'has_errors', 'checking', 'review', 'clean', 'returned'}
    clean = c.get('/api/packages', params={'status': 'clean'}).json()
    assert clean['total'] >= 1 and all(i['status'] == 'clean' for i in clean['items'])
    two = c.get('/api/packages', params={'status': 'clean,has_errors'}).json()['items']
    assert {i['status'] for i in two} == {'clean', 'has_errors'}
    uks = c.get('/api/packages', params={'customer': 'КГКУ «УКС»'}).json()['items']
    assert uks and all(i['customer'] == 'КГКУ «УКС»' for i in uks)
    assert [i['title'] for i in c.get('/api/packages', params={'q': 'диксон'}).json()['items']] == ['Водоснабжение, пос. Диксон']
    assert c.get('/api/packages', params={'q': '0319300000126000017'}).json()['items'][0]['id'] == PID
    assert c.get('/api/packages', params={'period': 'today'}).json()['total'] < 5
    assert c.get('/api/packages', params={'per_page': 2, 'page': 3}).json()['items'].__len__() == 1
    s = c.get('/api/packages/summary').json()
    assert s['has_errors'] == 1 and s['checking'] == 1 and s['total'] == 5


def test_decision_recounts_counts_and_status(c):
    before = c.get(f'/api/packages/{PID}').json()
    errors = c.get(f'/api/jobs/{JID}/findings', params={'severity': 'error'}).json()['items']
    assert before['status'] == 'has_errors' and before['counts']['errors'] == len(errors)
    r = c.post(f'/api/jobs/{JID}/findings/{errors[0]["finding_id"]}/decision', json={'decision': 'dismissed', 'comment': 'не ошибка'})
    assert r.status_code == 200 and r.json()['finding']['decision'] == 'dismissed'
    assert r.json()['package']['counts']['errors'] == len(errors) - 1
    assert c.get('/api/packages', params={'status': 'has_errors'}).json()['items'][0]['counts']['errors'] == len(errors) - 1
    for f in errors[1:]:
        c.post(f'/api/jobs/{JID}/findings/{f["finding_id"]}/decision', json={'decision': 'accepted'})
    p = c.get(f'/api/packages/{PID}').json()
    assert p['counts']['errors'] == 0 and p['status'] in ('review', 'clean')
    assert p['tabs']['document'] == p['counts']['review']
    rows = c.get(f'/api/jobs/{JID}/report/preview').json()['rows']
    assert errors[0]['finding_id'] not in {x['finding_id'] for x in rows}            # «не ошибка» не уходит в Word
    assert c.get(f'/api/jobs/{JID}/findings', params={'decision': 'open', 'severity': 'error'}).json()['total'] == 0
    assert c.post(f'/api/jobs/{JID}/findings/F1/decision', json={'decision': 'maybe'}).status_code == 422


def test_job_steps_advance_and_finish(c, monkeypatch):
    monkeypatch.setattr(mock_api, 'STEP_SEC', 0.05)
    pid = c.post('/api/packages', files=[('files', ('ТЗ.docx', b'x'))]).json()['id']
    jid = c.post(f'/api/packages/{pid}/check', json={'mode': 'full'}).json()['job_id']
    j = c.get(f'/api/jobs/{jid}').json()
    assert j['stage'] == 'ingest' and [s['state'] for s in j['steps']] == ['now', 'wait', 'wait', 'wait']
    assert j['result'] is None and c.get(f'/api/jobs/{jid}/findings').status_code == 409
    assert c.get('/api/packages', params={'status': 'checking'}).json()['total'] == 2
    time.sleep(0.12)
    j = c.get(f'/api/jobs/{jid}').json()
    assert [s['state'] for s in j['steps']][:3] == ['done', 'done', 'now'] and 'detail' in j['steps'][0]
    time.sleep(0.12)
    j = c.get(f'/api/jobs/{jid}').json()
    assert j['stage'] == 'done' and all(s['state'] == 'done' for s in j['steps']) and j['result']['findings']
    p = c.get(f'/api/packages/{pid}').json()
    assert p['status'] == 'has_errors' and p['tabs'] and p['checked_at'] and p['progress'] is None


def test_matrix_norms_etalon_filters(c):
    m = c.get(f'/api/jobs/{JID}/matrix', params={'only': 'diff'}).json()
    assert m['rows'] and all(r['result']['tone'] != 'ok' for r in m['rows'])
    n = c.get(f'/api/jobs/{JID}/norms', params={'status': 'bad'}).json()
    assert n['items'] and all(x['status'] in ('replaced', 'cancelled') for x in n['items'])
    e = c.get(f'/api/jobs/{JID}/etalon', params={'etalon_id': 'boiler_solid_fuel_44fz'}).json()
    assert set(e['counts']) == {'missing', 'differs', 'extra', 'same'} and sum(e['counts'].values()) == len(e['rows'])
    segs = {s['segment_id'] for f in mock_api.D['segments'].values() for s in f['segments']}
    assert all(r['package']['segment_id'] in segs for r in e['rows'] if r['package'])
    z = c.get(f'/api/jobs/{JID}/review.zip')
    assert 'attachment' in z.headers['content-disposition'] and zipfile.ZipFile(io.BytesIO(z.content)).namelist()


def test_mock_data_matches_real_formats():
    """Записанные ответы — из настоящего API: segment_id в замечаниях и матрице есть в тексте файлов."""
    D = mock_api.D
    segs = {s['segment_id'] for f in D['segments'].values() for s in f['segments']}
    for f in D['findings']['items']:
        assert {w['segment_id'] for w in f['what_written']} <= segs
    for r in D['matrix']['rows']:
        assert {c['segment_id'] for c in r['cells'] if c} <= segs
    assert D['package']['tabs']['document'] == D['findings']['total']


def test_eis_notices(c):
    """Экран «Аналитика ЕИС»: закупки по типу ошибки и заказчику; у закупки, загруженной пакетом, есть package_id."""
    all_ = c.get('/api/eis/notices', params={'per_page': 200}).json()
    assert all_['total'] == c.get('/api/eis/stats').json()['checked']
    t = c.get('/api/eis/stats').json()['types'][0]
    r = c.get('/api/eis/notices', params={'type': t['type'], 'per_page': 200}).json()
    assert r['total'] == t['packages'] and r['type_name'] == t['name']
    assert all(any(x['type'] == t['type'] for x in n['types']) for n in r['items'])
    cust = c.get('/api/eis/stats').json()['customers'][0]
    assert c.get('/api/eis/notices', params={'customer': cust['customer']}).json()['total'] == cust['checked']
    linked = {n['reg_number']: n['package_id'] for n in all_['items'] if n['package_id']}
    assert linked.get('0319300000126000017') == PID
