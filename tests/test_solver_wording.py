"""Куратор АГЗ (09.12): «24 месяца» и «не менее 24 месяцев» в разных местах — ошибка."""
from reviser.checkers.solver import check
from reviser.contracts import Loc, Requirement, Segment


def _case(op_b, val_b):
    segs = [Segment(segment_id='a', file='A.docx', loc=Loc(), text='Гарантийный срок 24 месяца'),
            Segment(segment_id='b', file='B.docx', loc=Loc(), text='Гарантийный срок')]
    reqs = [Requirement(req_id='1', segment_id='a', object='работы', parameter='гарантийный срок', operator='=',
                        value=24, unit='месяцев', quote='24 месяца'),
            Requirement(req_id='2', segment_id='b', object='работы', parameter='гарантийный срок', operator=op_b,
                        value=val_b, unit='месяцев', quote='не менее')]
    return check(reqs, segs, None)


def test_exact_vs_bound_same_value_is_error():
    f = _case('>=', 24)
    assert [x.type for x in f] == ['threshold_mismatch'] and f[0].severity == 'error'


def test_same_wording_no_finding():
    assert _case('=', 24) == []
