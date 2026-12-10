"""Сверка настоящего API с ТЗ на бэкенд (docs/backend-spec.md, 4.1–4.9), ZAKUP-98.

Ручки экранов 01–07 проверяет tests/test_packages.py; здесь — то, что добавлено по итогам сверки:
фильтры и поля экрана 08 в GET /api/eis/stats (4.9), «проверьте год редакции» для НПА (4.7).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from reviser.api import app
from reviser.eis.store import connect


@pytest.fixture
def eis_dir(tmp_path, monkeypatch):
    root = tmp_path / 'eis'
    db = connect(root)
    rows = [  # номер, способ, объект, заказчик, дата, замечаний, ошибка?, устаревший НПА?
        ('0119200000125000001', 'Электронный аукцион', 'Котельная', 'КГКУ «УКС», Красноярский край', '15.11.2025', 2, True, True),
        ('0119200000126000002', 'Электронный аукцион', 'Школа', 'КГКУ «УКС», Красноярский край', '01.12.2026', 1, True, False),
        ('0119200000126000003', 'Открытый конкурс', 'Котельная', 'Администрация, Таймырский район', '02.12.2026', 0, False, False),
    ]
    for reg, method, obj, cust, pub, n, err, old in rows:
        db.execute('insert into notices(reg_number, method, object, customer, published, status) values(?,?,?,?,?,?)',
                   (reg, method, obj, cust, pub, 'imported'))
        db.execute("insert into files(reg_number, uid, name, status, is_tz) values(?, 'u', 'ТЗ.docx', 'ok', 1)", (reg,))
        db.execute("insert into runs(reg_number, status, mode, files_in, findings, cost_rub, seconds) "
                   "values(?, 'done', 'rules', 1, ?, 1.5, 3)", (reg, n))
        for i in range(n):
            db.execute('insert into findings values(?,?,?,?,?,?,?,?)',
                       (reg, f'F{i + 1}', 'unit_mismatch', 'error' if err else 'review', 'solver', 't', 'a', 0))
        if old:
            db.execute("insert into norms values(?, 'СНиП 23-01-99', 'SNIP', 'replaced', 'СП 131.13330.2020')", (reg,))
    db.commit()
    monkeypatch.setenv('REVISER_EIS_DIR', str(root))
    return root


def test_eis_stats_spec_fields(eis_dir):
    s = TestClient(app).get('/api/eis/stats').json()
    assert s['checked'] == 3 and 'months' in s and 'old_norms' in s      # прежний формат не сломан
    k = s['kpi']
    assert (k['checked'], k['downloaded']) == (3, 3)
    assert k['share_errors'] == pytest.approx(2 / 3, abs=1e-3) and k['share_old_norms'] == pytest.approx(1 / 3, abs=1e-3)
    assert k['cost_rub'] == 4.5 and k['cost_per_package_rub'] == 1.5
    assert s['by_month'] == [{'month': '2025-11', 'share_errors': 1.0, 'checked': 1},
                             {'month': '2026-12', 'share_errors': 0.5, 'checked': 2}]
    assert s['top_bad_norms'] == [{'code': 'СНиП 23-01-99', 'replaced_by': 'СП 131.13330.2020', 'count': 1}]


def test_eis_stats_filters(eis_dir):
    c = TestClient(app)
    get = lambda **p: c.get('/api/eis/stats', params=p).json()  # noqa: E731
    assert get(year=2026)['checked'] == 2
    assert get(year=2026, method='Открытый конкурс')['checked'] == 1
    assert get(object='Котельная')['checked'] == 2
    s = get(region='Таймырский')
    assert s['checked'] == 1 and s['kpi']['share_errors'] == 0 and s['filters']['region'] == 'Таймырский'
    assert get()['checked'] == 3                                          # срез не трогает базу


def test_eis_notices(eis_dir):
    """Экран «Аналитика ЕИС»: клик по типу ошибки или заказчику → закупки; package_id ведёт на экран пакета."""
    from reviser import store                     # база пакетов — во временной папке (tests/conftest.py)
    c = TestClient(app)
    r = c.get('/api/eis/notices', params={'type': 'unit_mismatch'}).json()
    assert r['total'] == 2 and r['type_name'] == 'разные единицы / виды дней'
    assert [n['reg_number'] for n in r['items']] == ['0119200000125000001', '0119200000126000002']  # больше замечаний — выше
    first = r['items'][0]
    assert (first['findings'], first['errors']) == (2, 2)
    assert first['types'] == [{'type': 'unit_mismatch', 'name': 'разные единицы / виды дней', 'count': 2}]
    assert first['url'].startswith('https://zakupki.gov.ru/') and first['package_id'] is None
    assert c.get('/api/eis/notices', params={'customer': 'Администрация, Таймырский район'}).json()['total'] == 1
    assert c.get('/api/eis/notices', params={'type': 'unit_mismatch', 'year': 2026}).json()['total'] == 1
    assert c.get('/api/eis/notices', params={'per_page': 1, 'page': 2}).json()['items'][0]['reg_number'] == '0119200000126000002'

    p = store.create_package('Котельная', purchase_number='0119200000125000001')
    r = c.get('/api/eis/notices', params={'type': 'unit_mismatch'}).json()
    try:
        assert r['items'][0]['package_id'] == p['id']
    finally:
        store.delete_package(p['id'])


def test_norm_action_future_year_with_dot():
    """ТЗ 4.7: not_found с годом редакции в будущем — «проверьте год редакции», и для «СП 4.13130.2099» (через точку)."""
    from reviser.contracts import NormRef
    from reviser.views import _norm_action
    nf = lambda code: NormRef(code=code, type='SP', status='not_found')  # noqa: E731
    assert _norm_action(nf('СП 4.13130.2099')) == 'проверьте год редакции'
    assert _norm_action(nf('ГОСТ 30735-2099')) == 'проверьте год редакции'
    assert _norm_action(nf('СП 4.13130.2013')).startswith('не нашли')
