"""Экстрактор на правилах (--no-llm): на цитатах эталона data/gold/case1.json солвер находит 4 обязательных."""
import json
from pathlib import Path

import pytest

from reviser.checkers.solver import check
from reviser.contracts import Loc, Segment
from reviser.extract.rules import extract_rules

GOLD = json.loads((Path(__file__).resolve().parents[1] / 'data' / 'gold' / 'case1.json').read_text(encoding='utf-8'))
REQUIRED = [e for e in GOLD['errors'] if e['required']]


def segs_of(errors):
    out = []
    for e in errors:
        for ev in e['evidence']:
            i = len(out)
            out.append(Segment(segment_id=f's{i}', file=ev['file'], section=ev.get('section', ''),
                               loc=Loc(kind='para', para=i), text=ev['quote']))
    return out


def one(text, section=''):
    return extract_rules([Segment(segment_id='s0', file='a.docx', section=section, loc=Loc(para=0), text=text)])


@pytest.mark.parametrize('err', REQUIRED, ids=[e['id'] for e in REQUIRED])
def test_required_from_text(err):
    fs = check(extract_rules(segs_of([err])), segs_of([err]))
    assert [(f.type, f.calculation) for f in fs] == [(err['type'], err['calculation'])]


def test_required_together_no_extra():
    ss = segs_of(REQUIRED)
    fs = check(extract_rules(ss), ss)
    assert sorted(f.type for f in fs) == sorted(e['type'] for e in REQUIRED)


def test_boilers_multiplier_with_adjective():
    r, = one('В составе котельной предусмотреть 3 (три) водогрейных котла номинальной тепловой мощностью 0,1 МВт каждый.')
    assert (r.multiplier, r.aggregate, r.object, r.parameter) == (3, 'each', 'котла', 'номинальной тепловой мощностью')


def test_total_power():
    r, = one('Суммарная установленная тепловая мощность котельной должна составлять не менее 0,4 МВт.')
    assert (r.aggregate, r.operator, r.parameter) == ('total', '>=', 'суммарная установленная тепловая мощность')


def test_object_removed_from_parameter():
    r, = one('Производительность локальных очистных сооружений — 11,0 м³/сут.')
    assert (r.object, r.parameter) == ('локальных очистных сооружений', 'производительность')


@pytest.mark.parametrize('text, param', [
    ('Подрядчик обязуется произвести ремонт или замену товара в течение 20 (двадцати) календарных дней.', 'срок ремонта или замены'),
    ('Подрядчик обязан обеспечить гарантийный ремонт в течение гарантийного срока: не менее 5 лет.', 'гарантийный срок'),
    ('Срок эксплуатации товара должен составлять не менее 15 лет.', 'срок эксплуатации товара'),
    ('Табличка установлена у входной двери на высоте не менее 1800 мм.', 'высота установки'),
    ('Высота помещений в чистоте должна быть не менее 2,75 м.', 'высота помещений'),
])
def test_parameter(text, param):
    assert one(text)[0].parameter == param


def test_placement_height_not_room_height():
    ss = [Segment(segment_id='s0', file='a.docx', section='Маркировка здания', loc=Loc(para=0),
                  text='Маркировочная табличка внутри модульного здания у входной двери на высоте не менее 1800 мм.'),
          Segment(segment_id='s1', file='b.docx', section='Модульное здание', loc=Loc(para=0),
                  text='Высота помещений в чистоте должна быть не менее 2,75 м.')]
    assert check(extract_rules(ss), ss) == []
