"""Массовая проверка выгрузки ЕИС (ZAKUP-84): очередь, повтор только изменившихся, воркеры, фон, продолжение."""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from reviser import pipeline
from reviser.contracts import Evidence, Finding
from reviser.eis import batch
from reviser.eis.download import import_dir
from reviser.eis.store import connect


def _finding(fid='F1'):
    return Finding(finding_id=fid, type='text_conflict', severity='warning', title='Разный срок',
                   evidence=[Evidence(segment_id='a#p0', file='ТЗ.docx', quote='срок')])


@pytest.fixture
def eis(tmp_path, monkeypatch):
    src = tmp_path / 'src'
    for i in range(3):
        d = src / f'Закупка 011920000012600000{i}'
        d.mkdir(parents=True)
        (d / 'Описание объекта закупки.docx').write_bytes(f'тз {i}'.encode())
    root = tmp_path / 'eis'
    db = connect(root)
    import_dir(db, src, root, log=lambda *_: None)
    calls = []

    def fake_run(paths, out_dir, reports=True, **kw):
        calls.append({'paths': [p.name for p in paths], 'reports': reports, 'out': out_dir.name})
        if 'boom' in out_dir.name:
            raise ValueError('битый файл')
        time.sleep(0.01)
        return SimpleNamespace(stats={'llm': {'cost_rub': 0.5}, 'seconds_total': 1.0},
                               files=[SimpleNamespace(status='parsed')], requirements=[], findings=[_finding()], norms=[])
    monkeypatch.setattr(pipeline, 'run', fake_run)
    return SimpleNamespace(db=db, root=root, src=src, calls=calls)


def test_checks_queue_once_and_without_reports(eis):
    res = batch.check_all(eis.db, root=eis.root, log=lambda *_: None)
    assert res['checked'] == 3 and res['failed'] == 0 and res['cost_rub'] == 1.5
    assert all(c['reports'] is False for c in eis.calls)          # массовая проверка: без Word-рецензий
    assert eis.db.execute('select count(*) from findings').fetchone()[0] == 3
    assert batch.pending(eis.db) == []
    assert batch.check_all(eis.db, root=eis.root, log=lambda *_: None)['total'] == 0   # повтор ничего не гоняет


def test_only_changed_package_rechecked(eis):
    batch.check_all(eis.db, root=eis.root, log=lambda *_: None)
    reg = '0119200000126000001'
    eis.db.execute('update files set sha256="другой" where reg_number=?', (reg,))
    eis.db.commit()
    assert batch.pending(eis.db) == [reg]
    assert len(batch.pending(eis.db, recheck=True)) == 3


def test_parallel_workers_and_failure_isolated(eis, monkeypatch):
    reg = '0119200000126000002'
    real = pipeline.run
    monkeypatch.setattr(pipeline, 'run', lambda paths, out_dir, **kw: real(paths, out_dir.with_name('boom') if out_dir.name == reg else out_dir, **kw))
    res = batch.check_all(eis.db, root=eis.root, log=lambda *_: None, workers=3)
    assert res['checked'] == 2 and res['failed'] == 1
    row = eis.db.execute('select status, error from runs where reg_number=?', (reg,)).fetchone()
    assert row['status'] == 'failed' and 'битый файл' in row['error']
    assert batch.pending(eis.db) == [reg]     # упавшая (сбой сети, 402 RouterAI) — снова в очереди на следующий запуск


def test_budget_stops(eis):
    res = batch.check_all(eis.db, root=eis.root, log=lambda *_: None, budget_rub=0.5)
    assert res['checked'] == 1 and 'бюджет' in res['stopped']


def test_failed_run_keeps_old_findings_until_replaced(eis):
    reg = '0119200000126000000'
    batch.check_all(eis.db, root=eis.root, log=lambda *_: None)
    batch._save(eis.db, reg, 'rules', 'h', 1, 1.0, job=SimpleNamespace(
        stats={}, files=[], requirements=[], findings=[_finding('F1'), _finding('F2')], norms=[]))
    assert eis.db.execute('select count(*) from findings where reg_number=?', (reg,)).fetchone()[0] == 2


def test_runner_background_and_resume(eis):
    r = batch.Runner()
    st = r.start(eis.root, workers=2)
    assert st['state'] == 'running' and st['total'] == 3
    with pytest.raises(RuntimeError):
        r.start(eis.root)
    r._thread.join(5)
    st = r.status()
    assert st['state'] == 'done' and st['checked'] == 3 and st['finished_at']
    assert json.loads((eis.root / 'batch.json').read_text(encoding='utf-8'))['state'] == 'done'
    assert not batch.resume_interrupted(eis.root, r)

    # сервер упал посреди проверки: маркер остался «running», одна закупка изменилась → продолжаем только её
    (eis.root / 'batch.json').write_text(json.dumps({'state': 'running', 'params': {'workers': 1, 'recheck': True}}),
                                         encoding='utf-8')
    eis.db.execute('update files set sha256="новый" where reg_number="0119200000126000000"')
    eis.db.commit()
    n = len(eis.calls)
    r2 = batch.Runner()
    assert batch.resume_interrupted(eis.root, r2)
    r2._thread.join(5)
    assert r2.status()['checked'] == 1 and len(eis.calls) == n + 1


def test_runner_stop(eis, monkeypatch):
    gate, started = threading.Event(), threading.Event()
    real = pipeline.run
    monkeypatch.setattr(pipeline, 'run', lambda *a, **kw: (started.set(), gate.wait(5), real(*a, **kw))[2])
    r = batch.Runner()
    r.start(eis.root, workers=1)
    assert started.wait(5)
    assert r.stop()['state'] == 'stopping'
    gate.set()
    r._thread.join(5)
    st = r.status()
    assert st['state'] == 'stopped' and st['checked'] == 1


def test_api_check(eis, monkeypatch):
    from fastapi.testclient import TestClient
    from reviser import api
    monkeypatch.setenv('REVISER_EIS_DIR', str(eis.root))
    monkeypatch.setattr(batch, 'RUNNER', batch.Runner())
    c = TestClient(api.app)
    assert c.get('/api/eis/check').json()['state'] == 'idle'
    r = c.post('/api/eis/check', json={'workers': 2})
    assert r.status_code == 202 and r.json()['total'] == 3
    batch.RUNNER._thread.join(5)
    assert c.get('/api/eis/check').json()['state'] == 'done'
    assert c.get('/api/eis/stats').json()['checked'] == 3
    monkeypatch.setenv('REVISER_EIS_DIR', str(eis.root / 'нет'))
    assert c.post('/api/eis/check').status_code == 404
