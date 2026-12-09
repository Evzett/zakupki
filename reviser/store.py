"""Хранилище пакетов и проверок (docs/backend-spec.md, раздел 2): SQLite + файлы на диске.

data/app/reviser.sqlite                       пакеты, проверки, решения по замечаниям, журнал
data/app/packages/{package_id}/in/            файлы пакета
data/app/packages/{package_id}/jobs/{job}/    результат проверки (result.json, segments.json, review/, report.docx)

Результат проверки целиком лежит в result.json; в БД — только то, что нужно спискам и фильтрам.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .config import ROOT

DATA_DIR = Path(os.environ.get('REVISER_DATA_DIR', ROOT / 'data' / 'app'))
_LOCK = threading.RLock()
_CONN: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS packages (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    purchase_number TEXT,
    customer TEXT,
    object_type TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_job_id TEXT,
    errors_count INTEGER NOT NULL DEFAULT 0,
    review_count INTEGER NOT NULL DEFAULT 0,
    scans_count INTEGER NOT NULL DEFAULT 0,
    norms_bad_count INTEGER NOT NULL DEFAULT 0,
    files_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    package_id TEXT NOT NULL REFERENCES packages(id) ON DELETE CASCADE,
    mode TEXT NOT NULL DEFAULT 'full',
    model TEXT,
    etalon_id TEXT,
    stage TEXT NOT NULL DEFAULT 'queued',
    progress TEXT,
    error TEXT,
    result_path TEXT,
    started_at TEXT,
    finished_at TEXT,
    cost_rub REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS decisions (
    job_id TEXT NOT NULL,
    finding_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    comment TEXT,
    decided_at TEXT NOT NULL,
    PRIMARY KEY (job_id, finding_id)
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    package_id TEXT,
    job_id TEXT,
    kind TEXT NOT NULL,
    payload TEXT,
    at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_package ON jobs(package_id);
CREATE INDEX IF NOT EXISTS events_package ON events(package_id);
"""

RUNNING = ('queued', 'ingest', 'extract', 'check', 'fixes', 'report')


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def conn() -> sqlite3.Connection:
    """Одно соединение на процесс; запись — под общей блокировкой (FastAPI и потоки проверок)."""
    global _CONN
    with _LOCK:
        if _CONN is None:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            c = sqlite3.connect(DATA_DIR / 'reviser.sqlite', check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute('PRAGMA foreign_keys = ON')
            c.execute('PRAGMA journal_mode = WAL')
            c.executescript(SCHEMA)
            _CONN = c
        return _CONN


def execute(sql: str, args: tuple | dict = ()) -> sqlite3.Cursor:
    with _LOCK:
        c = conn()
        cur = c.execute(sql, args)
        c.commit()
        return cur


def query(sql: str, args: tuple | dict = ()) -> list[dict]:
    with _LOCK:
        return [dict(r) for r in conn().execute(sql, args).fetchall()]


def one(sql: str, args: tuple | dict = ()) -> dict | None:
    rows = query(sql, args)
    return rows[0] if rows else None


def recover_interrupted() -> int:
    """Проверки, прерванные перезапуском сервера, — в failed (ТЗ, раздел 5)."""
    msg = 'сервер перезапускался, запустите ещё раз'
    stuck = query(f'SELECT id, package_id FROM jobs WHERE stage IN ({",".join("?" * len(RUNNING))})', RUNNING)
    for j in stuck:
        execute('UPDATE jobs SET stage=?, error=?, finished_at=? WHERE id=?', ('failed', msg, now(), j['id']))
        execute("UPDATE packages SET status='failed', updated_at=? WHERE id=? AND last_job_id=?",
                (now(), j['package_id'], j['id']))
    return len(stuck)


# ---------- пакеты ----------

def package_dir(package_id: str) -> Path:
    return DATA_DIR / 'packages' / package_id


def job_dir(package_id: str, job_id: str) -> Path:
    return package_dir(package_id) / 'jobs' / job_id


def create_package(title: str, **fields) -> dict:
    pid, t = new_id(), now()
    (package_dir(pid) / 'in').mkdir(parents=True, exist_ok=True)
    execute('INSERT INTO packages (id, title, purchase_number, customer, object_type, status, created_at, updated_at) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (pid, title, fields.get('purchase_number'), fields.get('customer'), fields.get('object_type'), 'new', t, t))
    return get_package(pid)


def get_package(pid: str) -> dict | None:
    return one('SELECT * FROM packages WHERE id=?', (pid,))


def update_package(pid: str, **fields) -> dict | None:
    if fields:
        cols = ', '.join(f'{k}=?' for k in fields)
        execute(f'UPDATE packages SET {cols}, updated_at=? WHERE id=?', (*fields.values(), now(), pid))
    return get_package(pid)


def delete_package(pid: str) -> None:
    jobs = [j['id'] for j in query('SELECT id FROM jobs WHERE package_id=?', (pid,))]
    for jid in jobs:
        execute('DELETE FROM decisions WHERE job_id=?', (jid,))
    execute('DELETE FROM jobs WHERE package_id=?', (pid,))
    execute('DELETE FROM events WHERE package_id=?', (pid,))
    execute('DELETE FROM packages WHERE id=?', (pid,))


def purge_package(pid: str) -> None:
    """Удалить пакет целиком: записи в БД и папку на диске (DELETE /api/packages/{id}, очистка старых)."""
    delete_package(pid)
    shutil.rmtree(package_dir(pid), ignore_errors=True)


# ---------- проверки ----------

def create_job(pid: str, mode: str, model: str | None, etalon_id: str | None) -> dict:
    jid = new_id()
    job_dir(pid, jid).mkdir(parents=True, exist_ok=True)
    execute('INSERT INTO jobs (id, package_id, mode, model, etalon_id, stage, started_at) VALUES (?, ?, ?, ?, ?, ?, ?)',
            (jid, pid, mode, model, etalon_id, 'queued', now()))
    execute("UPDATE packages SET last_job_id=?, status='checking', updated_at=? WHERE id=?", (jid, now(), pid))
    return get_job(jid)


def get_job(jid: str) -> dict | None:
    j = one('SELECT * FROM jobs WHERE id=?', (jid,))
    if j and j.get('progress'):
        j['progress'] = json.loads(j['progress'])
    return j


def update_job(jid: str, **fields) -> None:
    if 'progress' in fields and not isinstance(fields['progress'], str):
        fields['progress'] = json.dumps(fields['progress'], ensure_ascii=False)
    cols = ', '.join(f'{k}=?' for k in fields)
    execute(f'UPDATE jobs SET {cols} WHERE id=?', (*fields.values(), jid))


# ---------- решения и журнал ----------

def decisions(jid: str) -> dict[str, dict]:
    return {d['finding_id']: d for d in query('SELECT * FROM decisions WHERE job_id=?', (jid,))}


def set_decision(jid: str, fid: str, decision: str, comment: str | None) -> None:
    execute('INSERT INTO decisions (job_id, finding_id, decision, comment, decided_at) VALUES (?, ?, ?, ?, ?) '
            'ON CONFLICT(job_id, finding_id) DO UPDATE SET decision=excluded.decision, comment=excluded.comment, '
            'decided_at=excluded.decided_at', (jid, fid, decision, comment, now()))


def log(kind: str, package_id: str | None = None, job_id: str | None = None, **payload) -> None:
    execute('INSERT INTO events (package_id, job_id, kind, payload, at) VALUES (?, ?, ?, ?, ?)',
            (package_id, job_id, kind, json.dumps(payload, ensure_ascii=False) if payload else None, now()))


def events(pid: str) -> list[dict]:
    rows = query('SELECT * FROM events WHERE package_id=? ORDER BY id', (pid,))
    for r in rows:
        r['payload'] = json.loads(r['payload']) if r['payload'] else None
    return rows
