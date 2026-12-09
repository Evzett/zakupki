"""Очистка старых пакетов (ZAKUP-102): reviser/retention.py и scripts/cleanup.py.

База — временная (conftest: REVISER_DATA_DIR); пакеты других тестов свежие и под очистку не попадают.
"""
from __future__ import annotations

import importlib.util
import io
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from reviser import retention, store

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('cleanup_script', ROOT / 'scripts' / 'cleanup.py')
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def _ago(days: float) -> str:
    return (datetime.now().astimezone() - timedelta(days=days)).isoformat(timespec='seconds')


def _package(age_days: float, job_stage: str | None = 'done', size: int = 50_000) -> str:
    p = store.create_package('пакет для очистки')
    (store.package_dir(p['id']) / 'in' / 'ТЗ.docx').write_bytes(b'x' * size)
    if job_stage:
        j = store.create_job(p['id'], 'quick', None, None)
        (store.job_dir(p['id'], j['id']) / 'result.json').write_text('{}', encoding='utf-8')
        store.execute('UPDATE jobs SET stage=?, started_at=?, finished_at=? WHERE id=?',
                      (job_stage, _ago(age_days), None if job_stage in store.RUNNING else _ago(age_days), j['id']))
        store.log('check_done', p['id'], j['id'])
    store.execute('UPDATE packages SET created_at=?, updated_at=? WHERE id=?', (_ago(age_days), _ago(age_days), p['id']))
    return p['id']


@pytest.fixture
def pkgs():
    ids = {'old': _package(30), 'old_nojob': _package(10, None), 'fresh': _package(1),
           'old_running': _package(30, 'extract'), 'old_queued': _package(20, 'queued')}
    # старый пакет, но проверку перезапустили вчера: старость — по последней проверке, а не по updated_at
    ids['old_rechecked'] = _package(30)
    store.execute('UPDATE jobs SET finished_at=? WHERE package_id=?', (_ago(1), ids['old_rechecked']))
    orphan = store.DATA_DIR / 'packages' / 'orphan0000ab'
    (orphan / 'in').mkdir(parents=True)
    (orphan / 'in' / 'x.pdf').write_bytes(b'y' * 1000)
    old_ts = time.time() - 40 * 86400
    os.utime(orphan, (old_ts, old_ts))
    ids['orphan'] = orphan
    yield ids
    for k, v in ids.items():
        if k != 'orphan':
            store.purge_package(v)
    import shutil
    shutil.rmtree(orphan, ignore_errors=True)


def _exists(pid: str) -> bool:
    return store.get_package(pid) is not None and store.package_dir(pid).is_dir()


def test_plan_only_old_and_not_running(pkgs):
    p = retention.plan(7)
    mine = {v for k, v in pkgs.items() if k != 'orphan'}
    assert set(p['packages']) & mine == {pkgs['old'], pkgs['old_nojob']}
    assert set(p['running']) & mine == {pkgs['old_running'], pkgs['old_queued']}
    assert pkgs['orphan'] in p['orphans']


def test_dry_run_deletes_nothing_and_prints_space(pkgs):
    out = io.StringIO()
    assert script.main(['--dry-run'], out=out) == 0
    text = out.getvalue()
    assert all(_exists(v) for k, v in pkgs.items() if k != 'orphan') and pkgs['orphan'].is_dir()
    assert 'Будет удалено пакетов старше 7 дн.: 2' in text and 'папок без записи в БД: 1' in text
    assert 'освободится' in text and 'КБ' in text and '--dry-run' in text
    assert 'Пропущено из-за идущей проверки: 2' in text


def test_cleanup_deletes_only_old(pkgs):
    old = pkgs['old']
    jid = store.get_package(old)['last_job_id']
    out = io.StringIO()
    assert script.main(['--days', '7'], out=out) == 0
    assert 'Удалено пакетов старше 7 дн.: 2' in out.getvalue() and 'освобождено' in out.getvalue()
    # консистентно: ни записи, ни папки, ни проверок, ни журнала
    assert store.get_package(old) is None and not store.package_dir(old).exists()
    assert store.get_job(jid) is None and store.events(old) == []
    assert not _exists(pkgs['old_nojob']) and not pkgs['orphan'].exists()
    for k in ('fresh', 'old_running', 'old_queued', 'old_rechecked'):
        assert _exists(pkgs[k]), k


def test_cleanup_returns_freed_bytes(pkgs):
    r = retention.cleanup(7, dry_run=True)
    assert r['deleted'] == 2 and r['freed'] >= 100_000 + 1000 and r['dry_run']
    r = retention.cleanup(7)
    assert r['deleted'] == 2 and r['freed'] >= 101_000
    assert retention.cleanup(7)['deleted'] == 0


def test_retention_days_env(monkeypatch):
    monkeypatch.delenv('REVISER_RETENTION_DAYS', raising=False)
    assert retention.retention_days() == 0 and retention.start_auto() is None
    monkeypatch.setenv('REVISER_RETENTION_DAYS', '14')
    assert retention.retention_days() == 14
    monkeypatch.setenv('REVISER_RETENTION_DAYS', 'неделя')
    assert retention.retention_days() == 0


def test_script_in_separate_process(tmp_path):
    """CLI отдельным процессом на своей пустой базе: --dry-run и настоящий запуск на «осиротевшей» папке."""
    data = tmp_path / 'app'
    env = {**os.environ, 'REVISER_DATA_DIR': str(data), 'REVISER_LOG_DIR': str(tmp_path / 'logs')}
    code = ("import sys; sys.path.insert(0, %r); from reviser import store; store.conn(); "
            "d = store.DATA_DIR / 'packages' / 'old1'; (d / 'in').mkdir(parents=True); "
            "(d / 'in' / 'a.docx').write_bytes(b'z' * 4096); import os; os.utime(d, (1, 1))") % str(ROOT)
    subprocess.run([sys.executable, '-c', code], env=env, check=True)
    cmd = [sys.executable, str(ROOT / 'scripts' / 'cleanup.py')]
    r = subprocess.run([*cmd, '--dry-run'], env=env, capture_output=True, text=True, check=True)
    assert 'освободится 4,0 КБ' in r.stdout and (data / 'packages' / 'old1').is_dir()
    r = subprocess.run(cmd, env=env, capture_output=True, text=True, check=True)
    assert 'освобождено 4,0 КБ' in r.stdout and not (data / 'packages' / 'old1').exists()
    assert (tmp_path / 'logs' / 'reviser.log').read_text(encoding='utf-8').count('"stage": "cleanup"') == 2
