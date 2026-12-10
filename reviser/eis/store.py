"""Каталог выгрузки в SQLite: закупки, файлы, результаты проверки, замечания, НПА."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / 'data' / 'eis'
PACKAGES = 'packages'                   # файлы закупки: <root>/packages/<номер>/

SCHEMA = '''
create table if not exists notices(
  reg_number text primary key, url text, method text, stage text, object text, customer text, customer_url text,
  price real, published text, updated text, extra text, query text,
  status text default 'found',          -- found | downloaded | partial | no_files | download_failed | imported
  error text, found_at text default current_timestamp);
create table if not exists files(
  reg_number text, uid text, name text, url text, path text, sha256 text, size integer, ext text,
  is_tz integer default 0,              -- 1: идёт в проверку (описание объекта, ТЗ, приложения)
  from_archive text,                    -- имя архива, если файл распакован из него
  status text default 'new',            -- new | ok | duplicate | failed | skipped | skipped_too_large
  error text, primary key(reg_number, uid, name));
create table if not exists links(      -- ссылки на документы из XML-извещений (FTP/архивы): без страницы «Документы»
  reg_number text, uid text, name text, url text, primary key(reg_number, uid));
create table if not exists runs(
  reg_number text primary key, status text, mode text, error text,
  files_in integer, parsed integer, scans integer, failed integer,
  requirements integer, findings integer, norms integer, cost_rub real, seconds real,
  checked_at text default current_timestamp,
  files_hash text);                     -- отпечаток файлов на момент проверки (ZAKUP-84)
create table if not exists findings(
  reg_number text, finding_id text, type text, severity text, source text, title text, files text, has_fix integer);
create table if not exists norms(
  reg_number text, code text, type text, status text, replaced_by text);
'''


def connect(root: Path = ROOT) -> sqlite3.Connection:
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / 'eis.sqlite')
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    # каталог, созданный до ZAKUP-84: добавить отпечаток файлов
    if 'files_hash' not in {r[1] for r in db.execute('pragma table_info(runs)')}:
        db.execute('alter table runs add column files_hash text')
    return db


def upsert_notice(db, n, query: str = '') -> bool:
    """True, если закупка новая."""
    new = db.execute('select 1 from notices where reg_number=?', (n.reg_number,)).fetchone() is None
    db.execute('''insert into notices(reg_number,url,method,stage,object,customer,customer_url,price,published,updated,extra,query)
                  values(?,?,?,?,?,?,?,?,?,?,?,?)
                  on conflict(reg_number) do update set stage=excluded.stage, updated=excluded.updated''',
               (n.reg_number, n.url, n.method, n.stage, n.object, n.customer, n.customer_url, n.price, n.published,
                n.updated, json.dumps(n.extra, ensure_ascii=False), query))
    return new
