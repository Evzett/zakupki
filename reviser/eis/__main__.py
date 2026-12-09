from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __doc__ as DOC
from .store import ROOT, connect


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(prog='python -m reviser.eis', description=DOC, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root', default=str(ROOT), help='папка выгрузки (по умолчанию data/eis)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('search', help='поиск закупок 44-ФЗ в ЕИС → каталог')
    s.add_argument('--query', default='', help='строка поиска, например «котельная» или «капитальный ремонт»')
    s.add_argument('--from', dest='date_from', default='', help='дата размещения с, ДД.ММ.ГГГГ')
    s.add_argument('--to', dest='date_to', default='', help='дата размещения по, ДД.ММ.ГГГГ')
    s.add_argument('--pages', type=int, default=10, help='страниц по 50 закупок')
    s.add_argument('--param', action='append', default=[], help='доп. параметр поиска ЕИС key=value (регион, ОКПД2…)')
    d = sub.add_parser('download', help='скачать файлы найденных закупок')
    d.add_argument('--limit', type=int)
    i = sub.add_parser('import', help='взять пакеты из папки: одна подпапка = одна закупка')
    i.add_argument('src')
    c = sub.add_parser('check', help='прогнать проверку по скачанным пакетам')
    c.add_argument('--llm', action='store_true', help='извлечение через LLM (по умолчанию правила, бесплатно)')
    c.add_argument('--model')
    c.add_argument('--budget-rub', type=float, help='остановиться, когда потрачено столько рублей')
    c.add_argument('--limit', type=int)
    c.add_argument('--offline', action='store_true', help='статус НПА только из кэша')
    c.add_argument('--recheck', action='store_true', help='перепроверить уже проверенные')
    sub.add_parser('stats', help='посчитать статистику → stats.json и stats.md')
    a = ap.parse_args(argv)
    root = Path(a.root)
    db = connect(root)

    if a.cmd in ('search', 'download'):
        from .client import EisClient
        from .download import download_all, search
        cli = EisClient()
        if a.cmd == 'search':
            extra = dict(p.split('=', 1) for p in a.param)
            print(f'Новых закупок: {search(cli, db, a.query, a.date_from, a.date_to, a.pages, extra=extra)}')
        else:
            print(download_all(cli, db, a.limit, root))
    elif a.cmd == 'import':
        from .download import import_dir
        print(f'Взято пакетов: {import_dir(db, Path(a.src), root)}')
    elif a.cmd == 'check':
        from .batch import check_all
        print(check_all(db, use_llm=a.llm, model=a.model, budget_rub=a.budget_rub, limit=a.limit,
                        norms_online=not a.offline, recheck=a.recheck, root=root))
    elif a.cmd == 'stats':
        from .stats import write
        s = write(db, root)
        print((root / 'stats.md').read_text(encoding='utf-8'))
        print(f'→ {root / "stats.json"}')


if __name__ == '__main__':
    main()
