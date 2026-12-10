"""Записать данные мок-сервера (reviser/mock_api.py) из ответов настоящего API (ZAKUP-98).

Собирает синтетический пакет из трёх .docx (тексты выдуманы, не из пакета заказчика) с заведомыми
противоречиями — гарантия 24 мес. против 12 мес., календарные против рабочих дней, 3 × 0,1 МВт против 0,4 МВт,
СНиП 23-01-99, — загружает его в настоящий API (fastapi.testclient, база во временной папке), проверяет
в быстром режиме без модели и записывает ответы ручек в data/mock/*.json. Так мок и бэкенд не расходятся.

    python scripts/record_mock.py            # перезаписать data/mock/*.json
    python scripts/record_mock.py --out DIR  # записать в другую папку

Список из 5 пакетов для экрана 01 (Хета, Дудинка, Хатанга, Диксон, Караул) — выдуманный: первый пакет — тот,
что проверили, остальные — с другими статусами и счётчиками.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MOCK_DIR = ROOT / 'data' / 'mock'

# Идентификаторы в моке постоянные, чтобы ссылки фронта не менялись от записи к записи
PKG_ID, JOB_ID = 'a1b2c3d4e5f6', 'j0b000000001'

# (файл, [(раздел, текст)]) — тексты выдуманы для мока, совпадения с настоящими ТЗ случайны
PACKAGE = [
    ('Описание объекта закупки.docx', [
        ('1. Общие сведения', 'Извещение № 0319300000126000017. Заказчик: МКУ «Служба заказчика». '
                              'Объект: модульная котельная и сети, пос. Тундровый.'),
        ('2. Котельная', 'Суммарная установленная тепловая мощность котельной должна составлять не менее 0,4 МВт.'),
        ('3. Гарантия', 'Гарантийный срок на оборудование составляет 24 месяца с даты подписания акта.'),
        ('4. Гарантийный ремонт', 'Срок гарантийного ремонта оборудования — 10 календарных дней.'),
        ('5. Нормативные документы', 'Расчётные температуры принять по СНиП 23-01-99 «Строительная климатология». '
                                     'Котельную проектировать по СП 89.13330.2016, фундаменты — по СП 53-101-98, '
                                     'противопожарные требования — по СП 4.13130.2027.'),
        ('6. Котлы', 'КПД водогрейных котлов — не менее 82 %. Рабочее давление теплоносителя — не более 0,6 МПа.'),
        ('7. Испытания', 'Комплексное опробование котельной под нагрузкой — не менее 72 часов.'),
        ('8. Срок службы', 'Нормативный срок службы котельной — не менее 15 лет.'),
    ]),
    ('Приложение 1 к ТЗ Котельная.docx', [
        ('1. Тепломеханическое оборудование', 'В составе котельной предусмотреть 3 (три) водогрейных котла '
                                              'номинальной тепловой мощностью 0,1 МВт каждый.'),
        ('2. Гарантия', 'Гарантийный срок на оборудование составляет 12 месяцев с даты подписания акта.'),
        ('3. Гарантийный ремонт', 'Срок гарантийного ремонта оборудования — 10 рабочих дней.'),
        ('4. Марка котлов', 'Котлы водогрейные марки КВр-0,1 «Тундра».'),
    ]),
    ('Приложение 2 к ТЗ Сети.docx', [
        ('1. Гарантия', 'Гарантийный срок на оборудование составляет 24 месяца с даты подписания акта.'),
        ('2. Гарантийный ремонт', 'Срок гарантийного ремонта оборудования — 10 календарных дней.'),
        ('3. Трубопроводы', 'Высота прокладки надземных трубопроводов — не менее 2,5 м.'),
    ]),
]

# Экран 01: ещё четыре пакета (выдуманы). Счётчики и статусы — разные, чтобы фильтры было на чём проверить.
OTHERS = [
    {'id': 'b2c3d4e5f6a1', 'title': 'Школа на 50 мест, г. Дудинка', 'purchase_number': '0319300000126000231',
     'customer': 'МКУ «Служба заказчика»', 'object_type': 'школа', 'files_count': 4, 'status': 'checking',
     'counts': {'errors': 0, 'review': 0, 'scans': 0, 'norms_bad': 0},
     'progress': {'step': 'Сверка между файлами и с НПА', 'percent': 60, 'stage': 'check'},
     'created_at': '2026-12-09T09:15:00+07:00'},
    {'id': 'c3d4e5f6a1b2', 'title': 'Детский сад, с. Хатанга', 'purchase_number': '0319300000126000188',
     'customer': 'КГКУ «УКС»', 'object_type': 'детский сад', 'files_count': 5, 'status': 'review',
     'counts': {'errors': 0, 'review': 3, 'scans': 1, 'norms_bad': 1},
     'created_at': '2026-12-08T16:20:00+07:00'},
    {'id': 'd4e5f6a1b2c3', 'title': 'Водоснабжение, пос. Диксон', 'purchase_number': '0319300000126000145',
     'customer': 'Администрация пос. Диксон', 'object_type': 'водоснабжение', 'files_count': 3, 'status': 'clean',
     'counts': {'errors': 0, 'review': 0, 'scans': 0, 'norms_bad': 0},
     'created_at': '2026-12-07T11:05:00+07:00'},
    {'id': 'e5f6a1b2c3d4', 'title': 'Очистные сооружения, с. Караул', 'purchase_number': '0319300000126000102',
     'customer': 'КГКУ «УКС»', 'object_type': 'очистные сооружения', 'files_count': 6, 'status': 'returned',
     'counts': {'errors': 2, 'review': 1, 'scans': 2, 'norms_bad': 2},
     'created_at': '2026-12-05T14:40:00+07:00'},
]


# Экран 07: в пакете из ТЗ 6 файлов — к трём записанным добавляем старый .doc и два скана (4 «прочитаем», 2 «скан»)
UPLOAD_EXTRA = [
    {'name': 'Приложение 3 к ТЗ ЛОС.doc', 'size': 524288, 'readable': 'convert', 'note': 'старый формат — переведём в DOCX'},
    {'name': 'Приложение 1.1 План котельной.pdf', 'size': 3145728, 'readable': 'scan',
     'note': 'скан или чертёж — текст не распознать'},
    {'name': 'Приложение 1.2 Генплан.pdf', 'size': 2097152, 'readable': 'scan', 'note': 'скан или чертёж — текст не распознать'},
]

# Экран 04 (ZAKUP-94 ещё не в настоящем API): строки сверки с data/etalons/boiler.json собираем вручную.
# id требования эталона → (статус, подстрока абзаца пакета). Остальные требования эталона — «missing».
ETALON_MAP = {
    'B01': ('differs', '0,4 МВт'), 'B02': ('same', 'КПД'), 'B04': ('same', '0,6 МПа'), 'B18': ('same', '72 час'),
    'B21': ('differs', 'СНиП 23-01-99'), 'B23': ('differs', '12 месяцев'), 'B24': ('differs', '10 рабочих'),
    'B25': ('same', '15 лет'),
}
ETALON_EXTRA = [('X1', 'Марка котлов без «или эквивалент»', 'B22', 'КВр-0,1')]


# Статусы НПА — из засеянного кэша (как в закрытом контуре, norms_online без сети): мок не зависит от standartgost.ru
NORMS_CACHE = {
    'СНиП 23-01-99': {'status': 'replaced', 'replaced_by': 'СП 131.13330.2020', 'title': 'Строительная климатология',
                      'source_url': 'https://standartgost.ru/g/СНиП_23-01-99'},
    'СП 89.13330.2016': {'status': 'active', 'title': 'Котельные установки',
                         'source_url': 'https://standartgost.ru/g/СП_89.13330.2016'},
    'СП 53-101-98': {'status': 'cancelled', 'title': 'Изготовление и контроль качества стальных строительных конструкций',
                     'note': 'срок действия до 01.07.2013', 'source_url': 'https://standartgost.ru/g/СП_53-101-98'},
    'СП 4.13130.2027': {'status': 'not_found', 'note': 'нет такой редакции в справочнике'},
}


def seed_norms_cache(d: Path) -> None:
    import sqlite3
    con = sqlite3.connect(d / 'norms.sqlite')
    con.execute('CREATE TABLE IF NOT EXISTS norms (code TEXT PRIMARY KEY, data TEXT, fetched REAL)')
    for code, data in NORMS_CACHE.items():
        con.execute('REPLACE INTO norms VALUES (?, ?, ?)', (code, json.dumps(data, ensure_ascii=False), time.time()))
    con.commit()
    con.close()


def build_package(d: Path) -> list[Path]:
    from docx import Document
    paths = []
    for name, blocks in PACKAGE:
        doc = Document()
        for section, text in blocks:
            doc.add_paragraph(section)
            doc.add_paragraph(text)
        doc.save(str(d / name))
        paths.append(d / name)
    return paths


def build_etalon(segments: dict) -> dict:
    et = json.loads((ROOT / 'data' / 'etalons' / 'boiler.json').read_text(encoding='utf-8'))
    segs = [s for f in segments.values() for s in f['segments']]

    def place(sub: str) -> dict:
        s = next(x for x in segs if sub in x['text'] and x['text'] != x['section'])
        short = next(f['short'] for f in segments.values() if s in f['segments'])
        return {'text': s['text'], 'where': f'{short}, {s["where"]}', 'segment_id': s['segment_id']}
    reqs = {r['id']: r for r in et['requirements']}
    rows = []
    for r in et['requirements']:
        status, sub = ETALON_MAP.get(r['id'], ('missing', None))
        rows.append({'id': r['id'], 'name': r['name'], 'etalon': r['typical_value'],
                     'package': place(sub) if sub else None, 'status': status})
    for rid, name, ref, sub in ETALON_EXTRA:
        rows.append({'id': rid, 'name': name, 'etalon': reqs[ref]['typical_value'], 'package': place(sub),
                     'status': 'extra'})
    order = {'missing': 0, 'differs': 1, 'extra': 2, 'same': 3}
    rows.sort(key=lambda r: (order[r['status']], r['id']))
    counts = {k: sum(r['status'] == k for r in rows) for k in order}
    return {'etalon': {'id': et['etalon_id'], 'title': et['title'], 'total': len(et['requirements'])},
            'rows': rows, 'counts': counts}


def build_eis(root: Path) -> None:
    """Каталог ЕИС из 120 выдуманных закупок — чтобы записать ответ /api/eis/stats с правдоподобными цифрами."""
    import random

    from reviser.eis.store import connect
    rnd = random.Random(98)
    db = connect(root)
    customers = ['КГКУ «УКС»', 'МКУ «Служба заказчика»', 'Администрация пос. Диксон', 'Администрация Таймырского района']
    objects = ['Котельная', 'Школа', 'Детский сад', 'Очистные сооружения', 'Водоснабжение']
    methods = ['Электронный аукцион', 'Открытый конкурс в электронной форме']
    types = ['value_mismatch', 'unit_mismatch', 'arithmetic', 'norm_status', 'vague_requirement', 'broken_xref']
    old = [('СНиП 23-01-99', 'СП 131.13330.2020'), ('СНиП 41-01-2003', 'СП 60.13330.2020'),
           ('СП 53-101-98', None), ('СНиП 2.04.01-85', 'СП 30.13330.2020')]
    for i in range(120):
        reg = f'03193000001260{i:05d}'
        pub = f'{rnd.randint(1, 28):02d}.{rnd.choice([7, 8, 9, 10, 11, 12]):02d}.2026'
        db.execute('insert into notices(reg_number, method, object, customer, published, status) values(?,?,?,?,?,?)',
                   (reg, rnd.choice(methods), rnd.choice(objects), rnd.choice(customers), pub, 'imported'))
        for k in range(rnd.randint(2, 6)):
            db.execute("insert into files(reg_number, uid, name, ext, size, status, is_tz) values(?,?,?,?,?,'ok',1)",
                       (reg, f'u{k}', f'Файл {k}.docx', '.docx', rnd.randint(50_000, 3_000_000)))
        n = rnd.choice([0, 0, 1, 2, 3, 5])
        db.execute("insert into runs(reg_number, status, mode, files_in, scans, findings, cost_rub, seconds) "
                   "values(?, 'done', 'llm', 4, ?, ?, ?, ?)", (reg, rnd.randint(0, 2), n, round(rnd.uniform(0.5, 3), 2),
                                                             round(rnd.uniform(10, 60), 1)))
        for j in range(n):
            t = rnd.choice(types)
            db.execute('insert into findings values(?,?,?,?,?,?,?,?)',
                       (reg, f'F{j + 1}', t, 'review' if t == 'vague_requirement' else 'error', 'solver', 't', 'a', 0))
        if rnd.random() < 0.3:
            code, rb = rnd.choice(old)
            db.execute('insert into norms values(?,?,?,?,?)', (reg, code, 'SNIP', 'replaced' if rb else 'cancelled', rb))
    db.commit()


def _replace_ids(obj, ids: dict[str, str]):
    """Подставить постоянные id вместо случайных во всех строках ответа."""
    s = json.dumps(obj, ensure_ascii=False)
    for old, new in ids.items():
        s = s.replace(old, new)
    return json.loads(s)


def record(out: Path) -> dict[str, object]:
    os.environ['REVISER_DATA_DIR'] = tempfile.mkdtemp(prefix='reviser_mock_')
    os.environ['REVISER_CACHE'] = tempfile.mkdtemp(prefix='reviser_mock_cache_')
    seed_norms_cache(Path(os.environ['REVISER_CACHE']))
    sys.path.insert(0, str(ROOT))
    from fastapi.testclient import TestClient

    from reviser.api import app

    src = Path(tempfile.mkdtemp(prefix='mock_pkg_'))
    paths = build_package(src)
    data: dict[str, object] = {}
    with TestClient(app) as c:
        files = [('files', (p.name, p.read_bytes(), 'application/octet-stream')) for p in paths]
        up = c.post('/api/packages', files=files)
        up.raise_for_status()
        pid = up.json()['id']
        jid = c.post(f'/api/packages/{pid}/check', json={'mode': 'quick'}).json()['job_id']
        t0 = time.monotonic()
        while (j := c.get(f'/api/jobs/{jid}').json())['stage'] not in ('done', 'failed'):
            if time.monotonic() - t0 > 300:
                raise SystemExit('проверка не закончилась за 5 минут')
            time.sleep(0.3)
        if j['stage'] != 'done':
            raise SystemExit(f'проверка упала: {j["error"]}')
        c.patch(f'/api/packages/{pid}', json={'title': 'Котельная и сети, пос. Хета'})

        get = lambda url, **params: c.get(url, params=params).raise_for_status().json()  # noqa: E731
        data['upload'] = up.json()
        data['job'] = j
        data['package'] = get(f'/api/packages/{pid}')
        data['files'] = get(f'/api/jobs/{jid}/files')
        data['segments'] = {f['name']: get(f'/api/jobs/{jid}/files/{f["name"]}/segments')
                            for f in data['files']['files']}
        data['findings'] = get(f'/api/jobs/{jid}/findings')
        data['matrix'] = get(f'/api/jobs/{jid}/matrix')
        data['norms'] = get(f'/api/jobs/{jid}/norms')
        data['report_preview'] = get(f'/api/jobs/{jid}/report/preview')
        data['config'] = get('/api/config')
        data['etalons'] = get('/api/etalons')
        data['health'] = get('/api/health')
        eis = Path(tempfile.mkdtemp(prefix='mock_eis_'))
        build_eis(eis)
        os.environ['REVISER_EIS_DIR'] = str(eis)
        data['eis_stats'] = get('/api/eis/stats')
        data['eis_notices'] = get('/api/eis/notices', per_page=200)

    # пути на сервере (JobResult.downloads) — к виду по умолчанию, время этапов — до сотых: запись не шумит в git
    data = _replace_ids(data, {pid: PKG_ID, jid: JOB_ID, os.environ['REVISER_DATA_DIR']: 'data/app'})
    st = data['job']['result']['stats']
    st.update({k: round(v, 2) for k, v in st.items() if k.startswith('seconds') and isinstance(v, float)})
    data['etalon'] = build_etalon(data['segments'])
    ec = data['etalon']['counts']
    data['package']['tabs']['etalon'] = ec['missing'] + ec['differs'] + ec['extra']   # в настоящем API пока null
    data['upload']['files'] += UPLOAD_EXTRA
    data['upload']['title'] = 'Описание объекта закупки'
    data['eis_stats']['generated_at'] = '2026-12-09T10:00:00'
    item = {k: data['package'][k] for k in ('id', 'title', 'purchase_number', 'customer', 'object_type',
                                            'files_count', 'status', 'status_ru', 'counts', 'progress', 'job_id')}
    item['created_at'] = '2026-12-09T10:42:00+07:00'
    from reviser.packages import STATUS_RU
    others = [{'status_ru': STATUS_RU[o['status']], 'progress': None, 'job_id': None, **o} for o in OTHERS]
    data['packages'] = {'items': [item, *others]}
    data['job']['elapsed'] = 8.0
    for k in ('upload', 'package'):            # файлы пакета загружены «на демо», а не сейчас
        data[k] = json.loads(json.dumps(data[k]).replace(data['package']['created_at'], item['created_at']))
    data['package']['history'] = []

    out.mkdir(parents=True, exist_ok=True)
    for name, obj in data.items():
        (out / f'{name}.json').write_text(json.dumps(obj, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--out', type=Path, default=MOCK_DIR)
    args = ap.parse_args()
    data = record(args.out)
    print(f'записано {len(data)} файлов в {args.out}: замечаний {data["findings"]["total"]}, '
          f'строк матрицы {data["matrix"]["counts"]["all"]}, НПА {data["norms"]["counts"]["total"]}')


if __name__ == '__main__':
    main()
