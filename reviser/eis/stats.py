"""Статистика по выгрузке: сколько пакетов с ошибками, каких, у каких заказчиков, какие НПА устарели.

Только счёт по каталогу, без LLM. Результат — data/eis/stats.json (для экрана «Аналитика ЕИС») и stats.md.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from .store import ROOT, SCHEMA

TYPE_RU = {
    'arithmetic': 'не сходится арифметика', 'value_mismatch': 'разные значения в файлах',
    'threshold_mismatch': 'разные пороги', 'unit_mismatch': 'разные единицы / виды дней',
    'norm_status': 'НПА отменён или заменён', 'norm_format': 'ошибка в обозначении НПА',
    'norm_value': 'значение против НПА', 'text_conflict': 'противоречие в тексте',
    'broken_xref': 'ссылка на несуществующее приложение или пункт',
    'vague_requirement': 'неизмеримая формулировка',
    'missing_info': 'не хватает обязательных сведений',
}


def _pct(a: int, b: int) -> float:
    return round(100 * a / b, 1) if b else 0.0


def _month(d: str) -> str:
    try:
        return datetime.strptime(d, '%d.%m.%Y').strftime('%Y-%m')
    except (TypeError, ValueError):
        return 'нет даты'


def compute(db, min_customer: int = 3) -> dict:
    one = lambda q, *a: db.execute(q, a).fetchone()[0]  # noqa: E731
    notices = one('select count(*) from notices')
    by_status = dict(db.execute('select status, count(*) from notices group by status').fetchall())
    checked = one("select count(*) from runs where status='done'")
    with_err = one("select count(distinct f.reg_number) from findings f join runs r using(reg_number) "
                   "where r.status='done' and f.severity='error'")
    with_any = one("select count(*) from runs where status='done' and findings>0")
    files = {
        'total': one('select count(*) from files'),
        'ok': one("select count(*) from files where status='ok'"),
        'duplicates': one("select count(*) from files where status='duplicate'"),
        'failed': one("select count(*) from files where status='failed'"),
        'to_check': one("select count(*) from files where is_tz=1 and status='ok'"),
        'by_ext': dict(db.execute("select coalesce(ext,'?'), count(*) from files group by ext order by 2 desc").fetchall()),
        'scans': one("select coalesce(sum(scans),0) from runs"),
        'parse_failed': one("select coalesce(sum(failed),0) from runs"),
        'size_mb': round(one('select coalesce(sum(size),0) from files') / 2 ** 20, 1),
    }
    types = [{'type': t, 'name': TYPE_RU.get(t, t), 'findings': n, 'packages': p, 'share_pct': _pct(p, checked)}
             for t, n, p in db.execute("select f.type, count(*), count(distinct f.reg_number) from findings f "
                                       "join runs r using(reg_number) where r.status='done' group by f.type order by 3 desc")]
    severity = dict(db.execute('select severity, count(*) from findings group by severity').fetchall())
    norms_bad = [{'code': c, 'status': s, 'replaced_by': rb, 'packages': p}
                 for c, s, rb, p in db.execute("select code, status, max(replaced_by), count(distinct reg_number) from norms "
                                               "where status in ('cancelled','replaced') group by code, status "
                                               "order by 4 desc limit 20")]
    norms_total = one('select count(distinct reg_number) from norms')
    pk_old_norm = one("select count(distinct reg_number) from norms where status in ('cancelled','replaced')")
    customers = [{'customer': c, 'checked': n, 'with_findings': w, 'share_pct': _pct(w, n), 'findings': fz}
                 for c, n, w, fz in db.execute(
                     "select n.customer, count(*), sum(r.findings>0), sum(r.findings) from runs r join notices n using(reg_number) "
                     "where r.status='done' and coalesce(n.customer,'')<>'' group by n.customer having count(*)>=? "
                     "order by 4*1.0/count(*) desc limit 20", (min_customer,))]
    months: dict[str, list[int]] = {}
    for pub, f, e in db.execute("select n.published, r.findings, exists(select 1 from findings x where "
                                "x.reg_number=r.reg_number and x.severity='error') from runs r join notices n "
                                "using(reg_number) where r.status='done'"):
        m = months.setdefault(_month(pub), [0, 0, 0])
        m[0] += 1
        m[1] += f > 0
        m[2] += e
    methods = [{'method': m or 'не указан', 'checked': n, 'share_pct': _pct(w, n)}
               for m, n, w in db.execute("select n.method, count(*), sum(r.findings>0) from runs r join notices n "
                                         "using(reg_number) where r.status='done' group by n.method order by 2 desc")]
    run = db.execute("select coalesce(sum(cost_rub),0), avg(seconds), sum(mode='llm'), sum(mode='rules'), "
                     "sum(status='failed'), sum(status='no_tz') from runs").fetchone()
    return {
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'notices': {'total': notices, **by_status},
        'checked': checked, 'no_tz': run[5] or 0, 'check_failed': run[4] or 0,
        'with_findings': with_any, 'with_findings_pct': _pct(with_any, checked),
        'with_errors': with_err, 'with_errors_pct': _pct(with_err, checked),
        'findings_total': sum(severity.values()), 'findings_per_package': round(sum(severity.values()) / checked, 2) if checked else 0,
        'severity': severity, 'types': types,
        'old_norms': {'packages': pk_old_norm, 'share_pct': _pct(pk_old_norm, checked), 'packages_with_norms': norms_total,
                      'top': norms_bad},
        'customers': customers, 'months': [{'month': k, 'checked': v[0], 'share_pct': _pct(v[1], v[0])} for k, v in sorted(months.items())],
        'methods': methods, 'files': files,
        'run': {'cost_rub': round(run[0], 2), 'avg_seconds': round(run[1] or 0, 1), 'llm': run[2] or 0, 'rules': run[3] or 0},
        # поля экрана 08 по ТЗ на бэкенд, 4.9 (доли — от 0 до 1)
        'kpi': {'checked': checked, 'downloaded': one('select count(distinct reg_number) from files'),
                'share_errors': round(with_err / checked, 3) if checked else 0.0,
                'share_old_norms': round(pk_old_norm / checked, 3) if checked else 0.0,
                'cost_rub': round(run[0], 2), 'cost_per_package_rub': round(run[0] / checked, 2) if checked else 0.0},
        'by_month': [{'month': k, 'share_errors': round(v[2] / v[0], 3) if v[0] else 0.0, 'checked': v[0]}
                     for k, v in sorted(months.items())],
        'top_bad_norms': [{'code': n['code'], 'replaced_by': n['replaced_by'], 'count': n['packages']} for n in norms_bad],
    }


def notices(db, type: str | None = None, customer: str | None = None,  # noqa: A002
            page: int = 1, per_page: int = 50) -> dict:
    """Проверенные закупки выгрузки для экрана «Аналитика ЕИС»: клик по типу ошибки или по заказчику.

    type — тип замечания (есть хотя бы одно такого типа); customer — заказчик как в compute()['customers'].
    Сначала закупки с большим числом замечаний."""
    where, args = ["r.status='done'"], []
    if type:
        where.append('exists(select 1 from findings x where x.reg_number=n.reg_number and x.type=?)')
        args.append(type)
    if customer:
        where.append('n.customer = ?')
        args.append(customer)
    w = ' and '.join(where)
    total = db.execute(f'select count(*) from notices n join runs r using(reg_number) where {w}', args).fetchone()[0]
    rows = db.execute(
        f"select n.reg_number, n.url, n.object, n.customer, n.method, n.price, n.published, coalesce(r.findings, 0), "
        f"(select count(*) from findings x where x.reg_number=n.reg_number and x.severity='error') "
        f"from notices n join runs r using(reg_number) where {w} "
        f"order by 8 desc, 9 desc, n.reg_number limit ? offset ?", (*args, per_page, (page - 1) * per_page)).fetchall()
    regs = [r[0] for r in rows]
    by_type: dict[str, list[dict]] = {}
    if regs:
        for reg, t, k in db.execute(f'select reg_number, type, count(*) from findings where reg_number in '
                                    f'({",".join("?" * len(regs))}) group by reg_number, type order by 3 desc, 2', regs):
            by_type.setdefault(reg, []).append({'type': t, 'name': TYPE_RU.get(t, t), 'count': k})
    items = [{'reg_number': reg, 'url': url, 'object': obj, 'customer': cust, 'method': method, 'price': price,
              'published': pub, 'findings': f, 'errors': e, 'types': by_type.get(reg, [])}
             for reg, url, obj, cust, method, price, pub, f, e in rows]
    return {'items': items, 'total': total, 'page': page, 'per_page': per_page,
            'type': type, 'type_name': TYPE_RU.get(type, type) if type else None, 'customer': customer}


def filtered(db, year: int | None = None, region: str | None = None, method: str | None = None,
             object: str | None = None) -> sqlite3.Connection:  # noqa: A002
    """Срез каталога по фильтрам экрана 08: копия в памяти только с подходящими закупками — compute() не меняется.

    year — год публикации; region — подстрока в заказчике или в данных извещения (отдельного поля региона нет);
    method — способ закупки; object — подстрока в объекте закупки."""
    where, args = [], []
    if year:
        where.append('published LIKE ?')
        args.append(f'%.{int(year)}%')
    if region:
        where.append('(customer LIKE ? OR extra LIKE ?)')
        args += [f'%{region}%'] * 2
    if method:
        where.append('method = ?')
        args.append(method)
    if object:
        where.append('object LIKE ?')
        args.append(f'%{object}%')
    if not where:
        return db
    path = next(r[2] for r in db.execute('pragma database_list') if r[1] == 'main')
    mem = sqlite3.connect(':memory:')
    mem.row_factory = sqlite3.Row
    mem.executescript(SCHEMA)
    mem.execute('attach database ? as src', (path,))
    regs = f'select reg_number from src.notices where {" and ".join(where)}'
    for t in ('notices', 'files', 'links', 'runs', 'findings', 'norms'):
        mem.execute(f'insert into main.{t} select * from src.{t} where reg_number in ({regs})', args)
    mem.commit()
    mem.execute('detach database src')
    return mem


def to_markdown(s: dict) -> str:
    L = [f'# Статистика по выгрузке ЕИС', '', f'Посчитано {s["generated_at"]}.', '',
         '| Показатель | Значение |', '| --- | --- |',
         f'| Закупок в каталоге | {s["notices"]["total"]} |',
         f'| Проверено пакетов | {s["checked"]} (без файлов ТЗ: {s["no_tz"]}, сбой: {s["check_failed"]}) |',
         f'| С замечаниями | {s["with_findings"]} — {s["with_findings_pct"]} % |',
         f'| С ошибками (severity=error) | {s["with_errors"]} — {s["with_errors_pct"]} % |',
         f'| Замечаний всего / на пакет | {s["findings_total"]} / {s["findings_per_package"]} |',
         f'| Пакетов с отменёнными или заменёнными НПА | {s["old_norms"]["packages"]} — {s["old_norms"]["share_pct"]} % |',
         f'| Файлов скачано / в проверку / сканов | {s["files"]["total"]} / {s["files"]["to_check"]} / {s["files"]["scans"]} |',
         f'| Объём | {s["files"]["size_mb"]} МБ |',
         f'| Стоимость LLM / среднее время на пакет | {s["run"]["cost_rub"]} ₽ / {s["run"]["avg_seconds"]} с |', '']
    if s['types']:
        L += ['## Типы замечаний', '', '| Тип | Замечаний | Пакетов | Доля пакетов |', '| --- | --- | --- | --- |']
        L += [f'| {t["name"]} | {t["findings"]} | {t["packages"]} | {t["share_pct"]} % |' for t in s['types']] + ['']
    if s['old_norms']['top']:
        L += ['## Устаревшие НПА — чаще всего', '', '| НПА | Статус | Замена | Пакетов |', '| --- | --- | --- | --- |']
        L += [f'| {n["code"]} | {n["status"]} | {n["replaced_by"] or "—"} | {n["packages"]} |' for n in s['old_norms']['top']] + ['']
    if s['customers']:
        L += ['## Заказчики (от 3 проверенных пакетов)', '', '| Заказчик | Пакетов | С замечаниями | Замечаний |',
              '| --- | --- | --- | --- |']
        L += [f'| {c["customer"]} | {c["checked"]} | {c["share_pct"]} % | {c["findings"]} |' for c in s['customers']] + ['']
    if s['months']:
        L += ['## По месяцам публикации', '', '| Месяц | Пакетов | С замечаниями |', '| --- | --- | --- |']
        L += [f'| {m["month"]} | {m["checked"]} | {m["share_pct"]} % |' for m in s['months']] + ['']
    L += ['## Форматы файлов', '', ', '.join(f'{k}: {v}' for k, v in s['files']['by_ext'].items()) or '—', '']
    return '\n'.join(L)


def write(db, root: Path = ROOT) -> dict:
    s = compute(db)
    (root / 'stats.json').write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding='utf-8')
    (root / 'stats.md').write_text(to_markdown(s), encoding='utf-8')
    return s


def download_report(db, root: Path = ROOT) -> str:
    """Итог выгрузки по каталогу: закупки и файлы по статусам, объём, последний запуск download."""
    notices = dict(db.execute('select status, count(*) from notices group by status').fetchall())
    files = {r[0]: (r[1], r[2] or 0) for r in db.execute('select status, count(*), sum(size) from files group by status')}
    ok = sum(files.get(k, (0, 0))[0] for k in ('ok', 'duplicate', 'skipped'))
    gb = sum(v[1] for v in files.values()) / 2**30
    lines = ['Закупки: ' + (', '.join(f'{k} {v}' for k, v in sorted(notices.items())) or 'нет'),
             'Файлы: ' + (', '.join(f'{k} {v[0]}' for k, v in sorted(files.items())) or 'нет'),
             f'Итого: скачано {ok} (≈{gb:.1f} ГБ, без учёта жёстких ссылок), ошибки {files.get("failed", (0, 0))[0]}, '
             f'пропущено {files.get("skipped_too_large", (0, 0))[0]} больше лимита + {files.get("duplicate", (0, 0))[0]} дублей',
             f'Ссылок из XML: {db.execute("select count(*) from links").fetchone()[0]}']
    last = Path(root) / 'logs' / 'last_download.json'
    if last.exists():
        s = json.loads(last.read_text(encoding='utf-8'))
        lines.append(f'Последний запуск {s["started"]} – {s["finished"]}: скачано {s["downloaded"]}, ошибки {s["errors"]}, '
                     f'пропущено {s["skipped"]}' + (f', остановлено: {s["stopped"]}' if s.get('stopped') else '')
                     + f'; журнал {s["log"]}')
    return '\n'.join(lines)
