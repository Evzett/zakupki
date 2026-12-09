"""Журнал сервера (ZAKUP-102): JSON-строки, без текста пакета, имён файлов и ключа API; обрезка > 300 символов.

Синтетический пакет из цитат эталона case1 (как tests/e2e/test_case1.py) проходит через API без модели, затем
logs/reviser.log сверяется с segments.json и цитатами result.json.
"""
from __future__ import annotations

import importlib.util
import json
import logging
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from reviser import config, logs, pipeline, store
from reviser.api import app

_spec = importlib.util.spec_from_file_location('e2e_case1', Path(__file__).parent / 'e2e' / 'test_case1.py')
case1 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(case1)

SECRET = 'sk-test-0123456789SECRETkey'
FIELDS = ('time', 'level', 'job_id', 'stage', 'seconds', 'cost')


def _wait(client, jid: str) -> dict:
    t0 = time.monotonic()
    while True:
        j = client.get(f'/api/jobs/{jid}').json()
        if j['stage'] in ('done', 'failed'):
            return j
        assert time.monotonic() - t0 < 120
        time.sleep(0.2)


@pytest.fixture(scope='module')
def run(tmp_path_factory):
    """Пакет через /api/packages и через /api/jobs, плюс упавшая проверка; ключ подменён на секрет."""
    mp = pytest.MonkeyPatch()
    log_dir = tmp_path_factory.mktemp('logs')
    mp.setenv('REVISER_LOG_DIR', str(log_dir))
    mp.setattr(config, 'LLM_API_KEY', SECRET)
    d = tmp_path_factory.mktemp('pkg')
    by_file: dict[str, list[tuple[str, str]]] = {}
    for e in case1.REQUIRED:
        for ev in e['evidence']:
            by_file.setdefault(ev['file'], []).append((ev.get('section') or e['title'], ev['quote']))
    paths = [case1._doc(d / (Path(n).stem + '.docx'), b) for n, b in by_file.items()]
    jobs = []
    with TestClient(app) as client:
        up = client.post('/api/packages', files=[('files', (p.name, p.read_bytes())) for p in paths]).json()
        jid = client.post(f'/api/packages/{up["id"]}/check', json={'mode': 'quick'}).json()['job_id']
        jobs.append((up['id'], jid, _wait(client, jid)))
        r = client.post('/api/jobs', files=[('files', (p.name, p.read_bytes())) for p in paths[:2]],
                        data={'use_llm': 'false'}).json()
        jobs.append((r['package_id'], r['job_id'], _wait(client, r['job_id'])))

        # упавшая проверка: в исключении путь с именем файла заказчика и ключ
        def boom(paths, out_dir, **kw):
            raise FileNotFoundError(f"не открыть '{paths[0]}' (ключ {SECRET}, Authorization: Bearer abc.def-123)")
        mp.setattr(pipeline, 'run', boom)
        jid = client.post(f'/api/packages/{up["id"]}/check', json={'mode': 'quick'}).json()['job_id']
        failed = _wait(client, jid)
        mp.undo()
        mp.setattr(config, 'LLM_API_KEY', SECRET)
        logging.getLogger('reviser.test').info('очень длинное сообщение ' + 'я' * 1000)
        logging.getLogger('reviser.test').info('ключ в сообщении: %s', SECRET)
    for h in logging.getLogger('reviser').handlers:
        h.flush()
    text = (log_dir / 'reviser.log').read_text(encoding='utf-8')
    mp.undo()
    return {'text': text, 'jobs': jobs, 'failed': failed, 'failed_id': jid, 'paths': paths, 'title': up['title']}


def test_jobs_done(run):
    assert all(j['stage'] == 'done' for _, _, j in run['jobs']), [j['error'] for _, _, j in run['jobs']]
    assert run['failed']['stage'] == 'failed'


def test_json_lines_with_fields(run):
    lines = [json.loads(s) for s in run['text'].splitlines()]
    assert len(lines) > 10
    assert all(all(k in x for k in FIELDS) for x in lines)
    stages = {x['stage'] for x in lines if x['job_id'] == run['jobs'][0][1]}
    assert {'queued', 'ingest', 'extract', 'check', 'report', 'done'} <= stages
    done = [x for x in lines if x['msg'] == 'проверка готова']
    assert len(done) == 2 and all(isinstance(x['seconds'], float) and x['cost'] == 0.0 for x in done)
    started = [x for x in lines if x['msg'] == 'этап начат' and x['stage'] == 'ingest']
    assert all(f.startswith('.docx, ') and f.endswith('КБ') for x in started for f in x['files'])


def _windows(s: str, n: int = 20, step: int = 5):
    s = ' '.join(s.split())
    return {s[i:i + n] for i in range(0, max(1, len(s) - n + 1), step)} if len(s) >= n else set()


def test_no_document_text(run):
    """Ни одного куска ≥ 20 символов из segments.json и из цитат/правок result.json."""
    text = ' '.join(run['text'].split())
    pieces = set()
    for pid, jid, _ in run['jobs']:
        out = store.job_dir(pid, jid) / 'out'
        for s in json.loads((out / 'segments.json').read_text(encoding='utf-8')):
            pieces |= _windows(s['text'])
        res = json.loads((out / 'result.json').read_text(encoding='utf-8'))
        for f in res['findings']:
            for ev in f['evidence']:
                pieces |= _windows(ev['quote'])
            for x in f.get('fixes') or []:
                pieces |= _windows(x.get('old') or '') | _windows(x.get('new') or '')
    assert len(pieces) > 100
    leaked = sorted(p for p in pieces if p in text)
    assert not leaked, leaked[:5]


def test_no_file_names_and_key(run):
    text = run['text']
    for p in run['paths']:
        assert p.stem not in text and p.name not in text
    assert run['title'] not in text
    assert SECRET not in text and 'abc.def-123' not in text
    assert str(store.DATA_DIR) not in text                      # и путей на сервере тоже нет


def test_failed_job_logged_safely(run):
    lines = [json.loads(s) for s in run['text'].splitlines()]
    x = next(x for x in lines if x['job_id'] == run['failed_id'] and x['level'] == 'ERROR')
    assert x['exc'].startswith('FileNotFoundError: ') and '.docx' in x['exc'] and '***' in x['exc']
    assert x['traceback'] and all(':' in f and ' ' in f for f in x['traceback'])
    assert any(f.startswith('reviser/packages.py:') for f in x['traceback'])
    assert SECRET not in (run['failed']['error'] or '')         # и на экран ключ не уходит


def test_long_message_truncated(run):
    lines = [json.loads(s) for s in run['text'].splitlines()]
    x = next(x for x in lines if x['msg'].startswith('очень длинное'))
    assert len(x['msg']) == logs.MAX_MSG and x['msg'].endswith('…')
    assert any(x['msg'] == 'ключ в сообщении: ***' for x in lines)


def test_safe_file(tmp_path):
    p = tmp_path / 'Описание объекта закупки.DOCX'
    p.write_bytes(b'x' * 125_000)
    assert logs.safe_file(p) == '.docx, 122 КБ'
    assert logs.safe_file('нет такого.pdf') == '.pdf'
    assert logs.safe_file('a.zip', size=3 * 2**20 + 2**19) == '.zip, 3,5 МБ'
    assert logs.safe_file('README') == 'без расширения'


def test_redact_paths_and_quotes():
    s = logs.redact("Package not found at '/srv/data/Приложение 2 к ТЗ Котельная.docx' и C:\\Users\\x\\Мой файл.pdf, "
                    'а ещё «Мощность котла 2,5 МВт, температура 95 °C»')
    assert 'Котельная' not in s and 'Мой файл' not in s and 'Мощность' not in s
    assert "'.docx'" in s and '.pdf' in s


def test_access_log_masks_file_names():
    assert logs.mask_url('/api/jobs/ab12/review/%D0%9E%D0%BF%D0%B8%D1%81.docx?errors=1') == '/api/jobs/ab12/review/*.docx?errors=1'
    assert logs.mask_url('/api/jobs/1/files/Описание.docx/segments') == '/api/jobs/1/files/*.docx/segments'
    assert logs.mask_url('/api/jobs/1/findings?file=Описание.docx&severity=error') == \
        '/api/jobs/1/findings?file=***&severity=error'
    assert logs.mask_url('/api/packages/1/files') == '/api/packages/1/files'
    rec = logging.LogRecord('uvicorn.access', logging.INFO, '', 0, '%s - "%s %s HTTP/%s" %d',
                            ('127.0.0.1:5000', 'GET', '/api/jobs/1/review/Хета ТЗ.docx', '1.1', 200), None)
    logs.MaskAccess().filter(rec)
    assert 'Хета' not in rec.getMessage() and '/review/*.docx' in rec.getMessage()


def test_rotation_settings(tmp_path):
    path = logs.setup(tmp_path)
    try:
        h = next(h for h in logging.getLogger('reviser').handlers if getattr(h, 'baseFilename', None))
        assert Path(h.baseFilename) == path.resolve() and h.maxBytes == 10 * 2**20 and h.backupCount == 5
        assert any(isinstance(f, logs.MaskAccess) for f in logging.getLogger('uvicorn.access').filters)
    finally:
        logs.setup()                                            # назад в каталог из conftest


def test_access_line_in_file_keeps_masked_url():
    rec = logging.LogRecord('uvicorn.access', logging.INFO, '', 0, '%s - "%s %s HTTP/%s" %d',
                            ('127.0.0.1:5000', 'GET', '/api/jobs/1/review/Хета ТЗ.docx?file=a.pdf', '1.1', 200), None)
    logs.MaskAccess().filter(rec)
    logs.Sanitize().filter(rec)
    line = json.loads(logs.JsonFormatter().format(rec))
    assert line['msg'] == '127.0.0.1:5000 - "GET /api/jobs/1/review/*.docx?file=*** HTTP/1.1" 200'
