"""Очистка старых пакетов (ZAKUP-102): scripts/cleanup.py и автоочистка сервера по REVISER_RETENTION_DAYS.

Пакет старый, если самое позднее из packages.updated_at, packages.created_at, jobs.started_at и jobs.finished_at
раньше, чем N дней назад. Пакет с идущей проверкой (job в store.RUNNING) не трогаем, даже если он старый.
Удаление консистентное — store.purge_package, как DELETE /api/packages/{id}: записи в SQLite (пакет, проверки,
решения, журнал) и папка data/app/packages/{id}. Папки без записи в БД (остались после сбоя) удаляются по mtime.
"""
from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from datetime import datetime, timedelta

from . import store
from .logs import ctx

log = logging.getLogger('reviser.retention')
DAY = 24 * 3600


def dir_size(path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return total


def human(n: int) -> str:
    for unit, k in (('ГБ', 2**30), ('МБ', 2**20), ('КБ', 2**10)):
        if n >= k:
            return f'{n / k:.1f} {unit}'.replace('.', ',')
    return f'{n} Б'


def _ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d if d.tzinfo else d.astimezone()


def _running(pid: str) -> bool:
    return bool(store.one(f'SELECT 1 AS x FROM jobs WHERE package_id=? AND stage IN ({",".join("?" * len(store.RUNNING))})',
                          (pid, *store.RUNNING)))


def plan(days: float, now: datetime | None = None) -> dict:
    """Что удалить: {'packages': [id], 'orphans': [папка], 'running': [id пропущенных из-за идущей проверки]}."""
    now = now or datetime.now().astimezone()
    border = now - timedelta(days=days)
    running = {r['package_id'] for r in store.query(
        f'SELECT DISTINCT package_id FROM jobs WHERE stage IN ({",".join("?" * len(store.RUNNING))})', store.RUNNING)}
    last_job = {r['package_id']: r for r in store.query(
        'SELECT package_id, MAX(COALESCE(finished_at, started_at)) AS f, MAX(started_at) AS s FROM jobs GROUP BY package_id')}
    old, skipped, known = [], [], set()
    for p in store.query('SELECT id, created_at, updated_at, status FROM packages'):
        known.add(p['id'])
        j = last_job.get(p['id']) or {}
        stamps = [t for t in map(_ts, (p['updated_at'], p['created_at'], j.get('f'), j.get('s'))) if t]
        if not stamps or max(stamps) >= border:
            continue
        (skipped if p['id'] in running else old).append(p['id'])
    orphans = []
    root = store.DATA_DIR / 'packages'
    if root.is_dir():
        for d in root.iterdir():
            if d.is_dir() and d.name not in known and d.stat().st_mtime < border.timestamp():
                orphans.append(d)
    return {'packages': old, 'orphans': orphans, 'running': skipped}


def cleanup(days: float, dry_run: bool = False) -> dict:
    """Удалить старые пакеты. {'deleted', 'orphans', 'freed', 'running', 'dry_run'}; freed — байты на диске."""
    p = plan(days)
    freed = sum(dir_size(d) for d in p['orphans'])
    for pid in list(p['packages']):
        if not dry_run and _running(pid):          # проверку запустили, пока составляли план
            p['packages'].remove(pid)
            p['running'].append(pid)
            continue
        freed += dir_size(store.package_dir(pid))
        if not dry_run:
            store.purge_package(pid)
    if not dry_run:
        for d in p['orphans']:
            shutil.rmtree(d, ignore_errors=True)
    res = {'deleted': len(p['packages']), 'orphans': len(p['orphans']), 'freed': freed,
           'running': len(p['running']), 'dry_run': dry_run}
    log.info('очистка старых пакетов', extra=ctx(stage='cleanup', days=days, **res))
    return res


def retention_days() -> float:
    """REVISER_RETENTION_DAYS: число дней; пусто или 0 — автоочистка выключена."""
    try:
        return max(0.0, float(os.environ.get('REVISER_RETENTION_DAYS', '') or 0))
    except ValueError:
        return 0.0


def start_auto(interval: float = DAY) -> threading.Thread | None:
    """Автоочистка в сервере: сразу при старте и затем раз в сутки (фоновый поток)."""
    days = retention_days()
    if not days:
        return None

    def loop() -> None:
        while True:
            try:
                cleanup(days)
            except Exception as exc:  # noqa: BLE001 — очистка не должна ронять сервер
                log.warning('автоочистка не удалась', exc_info=exc, extra=ctx(stage='cleanup'))
            time.sleep(interval)

    t = threading.Thread(target=loop, name='retention', daemon=True)
    t.start()
    return t
