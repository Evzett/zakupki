"""Решение ФАС в пакете: распознаётся по тексту и отделяется от документов заказчика (ZAKUP-123)."""
from reviser.contracts import Loc, Segment
from reviser.fas import split_decisions


def _s(file, i, text):
    return Segment(segment_id=f'{file}#p{i}', file=file, loc=Loc(), text=text)


def test_fas_decision_split():
    segs = [_s('ТЗ.docx', 0, 'Гарантийный срок 24 месяца.'),
            _s('решение.pdf', 0, 'Управление Федеральной антимонопольной службы по Красноярскому краю'),
            _s('решение.pdf', 1, 'РЕШЕНИЕ по делу № 024/06/33-1234/2026'),
            _s('решение.pdf', 2, 'Комиссия, рассмотрев жалобу, признала её обоснованной.')]
    rest, decisions = split_decisions(segs)
    assert [s.file for s in rest] == ['ТЗ.docx']
    assert list(decisions) == ['решение.pdf']


def test_plain_tz_is_not_decision():
    segs = [_s('ТЗ.docx', 0, 'Решение о закупке принято заказчиком.'),
            _s('ТЗ.docx', 1, 'Соответствие требованиям антимонопольного законодательства.')]
    rest, decisions = split_decisions(segs)
    assert not decisions and len(rest) == 2
