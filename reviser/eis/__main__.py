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
    f = sub.add_parser('ftp', help='XML-извещения 44-ФЗ с FTP открытых данных ЕИС → каталог и ссылки на документы')
    f.add_argument('--region', action='append', required=True, help='имя региона на FTP, напр. Krasnojarskij_kraj (можно несколько)')
    f.add_argument('--from', dest='date_from', default='', help='период архивов с, ДД.ММ.ГГГГ')
    f.add_argument('--to', dest='date_to', default='', help='по, ДД.ММ.ГГГГ')
    f.add_argument('--host', default=None, help='FTP-хост (по умолчанию ftp.zakupki.gov.ru)')
    f.add_argument('--min-price', type=float, default=500_000, help='НМЦК от, ₽ (docs/eis-dataset.md: 500 000)')
    f.add_argument('--okpd', action='append', default=[], help='префикс ОКПД2 (можно несколько), напр. 41.20')
    x = sub.add_parser('xml', help='то же из XML/ZIP извещений, скачанных заранее (файлы или папки)')
    x.add_argument('src', nargs='+')
    x.add_argument('--min-price', type=float, default=500_000)
    x.add_argument('--okpd', action='append', default=[])
    e = sub.add_parser('estimate', help='оценить место на диске под очередь закупок и проверить свободное')
    e.add_argument('--files', type=int, default=100_000, help='целевое число файлов для оценки')
    d = sub.add_parser('download', help='скачать файлы найденных закупок (продолжает с места обрыва)')
    d.add_argument('--limit', type=int)
    d.add_argument('--max-mb', type=float, default=50, help='не качать файлы больше, МБ (0 — без лимита)')
    d.add_argument('--min-free-gb', type=float, default=5, help='остановиться, если на диске свободно меньше, ГБ')
    d.add_argument('--force', action='store_true', help='качать, даже если по оценке места не хватает')
    d.add_argument('--delay', type=float, default=1.0, help='пауза между запросами, с (не меньше 1)')
    sub.add_parser('report', help='итог по каталогу: закупки и файлы по статусам, последний запуск')
    i = sub.add_parser('import', help='взять пакеты из папки: одна подпапка = одна закупка')
    i.add_argument('src')
    c = sub.add_parser('check', help='прогнать проверку по скачанным пакетам')
    c.add_argument('--llm', action='store_true', help='извлечение через LLM (по умолчанию правила, бесплатно)')
    c.add_argument('--model')
    c.add_argument('--budget-rub', type=float, help='остановиться, когда потрачено столько рублей')
    c.add_argument('--limit', type=int)
    c.add_argument('--offline', action='store_true', help='статус НПА только из кэша')
    c.add_argument('--recheck', action='store_true', help='перепроверить и те, чьи файлы не менялись с прошлой проверки')
    c.add_argument('--workers', type=int, default=1, help='сколько закупок проверять параллельно')
    c.add_argument('--reports', action='store_true', help='писать и Word-рецензии (по умолчанию только result.json)')
    sub.add_parser('stats', help='посчитать статистику → stats.json и stats.md')
    a = ap.parse_args(argv)
    root = Path(a.root)
    db = connect(root)

    if a.cmd in ('search', 'download'):
        from .client import EisClient
        from .download import download_all, search
        cli = EisClient(delay=max(1.0, getattr(a, 'delay', 1.0)))
        if a.cmd == 'search':
            extra = dict(p.split('=', 1) for p in a.param)
            print(f'Новых закупок: {search(cli, db, a.query, a.date_from, a.date_to, a.pages, extra=extra)}')
        else:
            s = download_all(cli, db, a.limit, root, max_mb=a.max_mb or None, min_free_gb=a.min_free_gb, force=a.force)
            print(f'Журнал: {s["log"]}')
    elif a.cmd == 'ftp':
        from .ftp import HOST, fetch, import_xml
        for reg in a.region:
            paths = fetch(reg, root, a.date_from, a.date_to, host=a.host or HOST)
            import_xml(db, paths, min_price=a.min_price or None, okpd=tuple(a.okpd), query=f'ftp:{reg}')
    elif a.cmd == 'xml':
        from .ftp import import_xml
        import_xml(db, a.src, min_price=a.min_price or None, okpd=tuple(a.okpd))
    elif a.cmd == 'estimate':
        from .disk import estimate
        est = estimate(db, root, target_files=a.files)
        print(est['text'])
        sys.exit(0 if est['fits'] and est.get('target_fits', True) else 2)
    elif a.cmd == 'report':
        from .stats import download_report
        print(download_report(db, root))
    elif a.cmd == 'import':
        from .download import import_dir
        print(f'Взято пакетов: {import_dir(db, Path(a.src), root)}')
    elif a.cmd == 'check':
        from .batch import check_all
        print(check_all(db, use_llm=a.llm, model=a.model, budget_rub=a.budget_rub, limit=a.limit,
                        norms_online=not a.offline, recheck=a.recheck, root=root, workers=a.workers,
                        reports=a.reports))
    elif a.cmd == 'stats':
        from .stats import write
        s = write(db, root)
        print((root / 'stats.md').read_text(encoding='utf-8'))
        print(f'→ {root / "stats.json"}')


if __name__ == '__main__':
    main()
