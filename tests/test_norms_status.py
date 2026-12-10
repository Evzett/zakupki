"""Покрытие разбора standartgost.ru и сохранения пометки «без года» поверх 404 (reviser/checkers/norms_status.py)."""
from types import SimpleNamespace

from reviser import config
from reviser.checkers import norms_status as ns
from reviser.contracts import Loc, NormRef, Segment
from reviser.extract.norms import extract_norms


def test_parse_status_active_cancelled_replaced_and_missing():
    html_active = '<title>ГОСТ 30735-2001</title><table><tr><td>Дата введения</td><td>01.01.2002</td></tr></table>'
    d = ns._parse_status(html_active)
    assert d['status'] == 'active' and d['title'] == 'ГОСТ 30735-2001'

    html_rep = '<table><tr><td>Дата введения</td><td>01.01.2012</td><td>Заменен на</td><td>СП 89.13330.2016</td></tr></table>'
    d2 = ns._parse_status(html_rep)
    assert d2['status'] == 'replaced' and d2['replaced_by'] == 'СП 89.13330.2016'

    html_canc = '<table><tr><td>Дата введения</td><td>01.01.1998</td><td>Завершение срока действия</td><td>01.01.2020</td></tr></table>'
    d3 = ns._parse_status(html_canc)
    assert d3['status'] == 'cancelled' and '01.01.2020' in d3['note']

    html_future = '<table><tr><td>Дата введения</td><td>01.01.2020</td><td>Завершение срока действия</td><td>01.01.2099</td></tr></table>'
    assert ns._parse_status(html_future)['status'] == 'active'

    assert ns._parse_status('<html><body>Нет карточки</body></html>')['status'] == 'not_found'


def test_fetch_status_http_200_404_and_network_error():
    class FakeClient:
        def __init__(self, mode):
            self.mode = mode

        def get(self, url, **kwargs):
            if self.mode == '200':
                return SimpleNamespace(status_code=200, text='<table><tr><td>Дата введения</td><td>01.01.2020</td></tr></table>')
            if self.mode == '404':
                return SimpleNamespace(status_code=404, text='Not found')
            raise ConnectionError('offline')

    assert ns.fetch_status('СП 60.13330.2020', FakeClient('200'))['status'] == 'active'
    r404 = ns.fetch_status('СП 4.13130', FakeClient('404'))
    assert r404['status'] == 'not_found' and r404['note'] == 'HTTP 404'
    rnet = ns.fetch_status('СП 4.13130', FakeClient('err'))
    assert rnet['status'] == 'not_found' and 'сеть' in rnet['note']


def test_check_status_preserves_formal_no_year_note_over_404(tmp_path, monkeypatch):
    monkeypatch.setattr(config, 'CACHE_DIR', tmp_path)
    monkeypatch.setattr(ns, '_reachable', lambda client, timeout=3.0: True)
    monkeypatch.setattr(ns, 'fetch_status', lambda code, client: {'status': 'not_found', 'source_url': 'https://x', 'note': 'HTTP 404'})

    # Первый прогон (онлайн) — 404 не затирает «без года»
    n1 = NormRef(code='СП 4.13130', type='SP', mentions=['s1'], note='обозначение без года редакции')
    ns.check_status([n1], online=True)
    assert n1.note == 'обозначение без года редакции'

    # Второй прогон (из кэша) — кэшированный 404 тоже не затирает «без года»
    n2 = NormRef(code='СП 4.13130', type='SP', mentions=['s1'], note='обозначение без года редакции')
    ns.check_status([n2], online=False)
    assert n2.note == 'обозначение без года редакции'


def test_extract_norms_pue_single_vs_dual_and_fz_note_preserved():
    segs = [
        Segment(segment_id='s1', file='a.docx', loc=Loc(), text='Монтаж по ПУЭ 7-е издание.'),
        Segment(segment_id='s2', file='a.docx', loc=Loc(), text='Соблюдать 261-ФЗ.'),
        Segment(segment_id='s3', file='b.docx', loc=Loc(),
                text='Федеральный закон от 23.11.2009 № 261 «Об энергосбережении».'),
    ]
    by_code = {n.code: n for n in extract_norms(segs)}
    assert by_code['ПУЭ'].note is None
    assert by_code['261-ФЗ'].note and 'без «-ФЗ»' in by_code['261-ФЗ'].note

    segs_dual = [Segment(segment_id='s4', file='a.docx', loc=Loc(), text='Применять ПУЭ 6-ое и 7-ое издания.')]
    pue = extract_norms(segs_dual)[0]
    assert pue.note and '6-ое и 7-ое' in pue.note and not pue.note.startswith('ПУЭ:')
