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


def test_fas_decision_split_ufas_abbrev():
    """В шапках региональных решений часто пишут сокращение «УФАС» без «антимонопольной службы»."""
    segs = [_s('Приложение3.docx', 0, 'Ширина > 450 и <= 500 мм.'),
            _s('решение_марийское.docx', 0, 'РЕШЕНИЕ'),
            _s('решение_марийское.docx', 1, 'Комиссии по контролю в сфере закупок по делу № 012/06/105-799/2026'),
            _s('решение_марийское.docx', 2, 'Комиссия Марийского УФАС России рассмотрела жалобу ООО на положения извещения.')]
    rest, decisions = split_decisions(segs)
    assert [s.file for s in rest] == ['Приложение3.docx']
    assert list(decisions) == ['решение_марийское.docx']


def test_plain_tz_is_not_decision():
    segs = [_s('ТЗ.docx', 0, 'Решение о закупке принято заказчиком.'),
            _s('ТЗ.docx', 1, 'Соответствие требованиям антимонопольного законодательства.')]
    rest, decisions = split_decisions(segs)
    assert not decisions and len(rest) == 2
