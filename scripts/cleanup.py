"""Удалить пакеты проверок старше N дней (ZAKUP-102). Логика — reviser/retention.py.

    python scripts/cleanup.py                       # старше 7 дней, каталог REVISER_DATA_DIR или data/app
    python scripts/cleanup.py --days 30 --dry-run   # только показать, что удалится и сколько места освободится
    python scripts/cleanup.py --data-dir /app/data/app

Удаляет консистентно, как DELETE /api/packages/{id}: записи в SQLite и папку пакета. Пакеты с идущей
проверкой не трогает. Можно запускать при работающем сервере (SQLite в режиме WAL).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None, out=None) -> int:
    out = out or sys.stdout
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--days', type=float, default=7, help='старше скольких дней удалять (по умолчанию 7)')
    ap.add_argument('--dry-run', action='store_true', help='ничего не удалять, только посчитать')
    ap.add_argument('--data-dir', help='каталог данных (reviser.sqlite и packages/); по умолчанию REVISER_DATA_DIR')
    a = ap.parse_args(argv)
    if a.days < 0:
        ap.error('--days не может быть отрицательным')
    if a.data_dir:
        os.environ['REVISER_DATA_DIR'] = a.data_dir   # до импорта reviser.store
    from reviser import logs, retention, store

    if a.data_dir and Path(a.data_dir).resolve() != store.DATA_DIR.resolve():
        print('--data-dir нельзя сменить после импорта reviser.store', file=sys.stderr)
        return 2
    if not (store.DATA_DIR / 'reviser.sqlite').exists():
        print(f'Базы нет: {store.DATA_DIR / "reviser.sqlite"} — удалять нечего', file=out)
        return 0
    logs.setup()
    r = retention.cleanup(a.days, dry_run=a.dry_run)
    what = 'Будет удалено' if a.dry_run else 'Удалено'
    space = 'освободится' if a.dry_run else 'освобождено'
    print(f'{what} пакетов старше {a.days:g} дн.: {r["deleted"]}'
          + (f', папок без записи в БД: {r["orphans"]}' if r['orphans'] else '')
          + f'; {space} {retention.human(r["freed"])}', file=out)
    if r['running']:
        print(f'Пропущено из-за идущей проверки: {r["running"]}', file=out)
    if a.dry_run:
        print('Это --dry-run: ничего не удалено', file=out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
