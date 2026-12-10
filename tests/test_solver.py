"""4 обязательных противоречия кейса на фиксированных требованиях (без LLM) + отсутствие ложных."""
import pytest

from reviser.checkers.solver import check, group_requirements, intersects, interval
from reviser.checkers.units import to_canon
from reviser.contracts import Loc, Requirement, Segment


def seg(i, file, text='t', section=''):
    return Segment(segment_id=f's{i}', file=file, section=section, loc=Loc(kind='para', para=i), text=text)


def R(i, sid, obj, par, op, v, unit, k=1, agg='each', vmax=None):
    return Requirement(req_id=f'r{i}', segment_id=sid, object=obj, parameter=par, operator=op, value=v,
                       value_max=vmax, unit=unit, multiplier=k, aggregate=agg, quote=f'{par} {v} {unit}')


SEGS = [seg(i, f'f{i % 2}.docx') for i in range(12)]


def types(fs):
    return sorted(f.type for f in fs)


def two_quotes(f):
    """Каждое парное замечание — две цитаты из двух разных мест."""
    return len(f.evidence) == 2 and len({e.segment_id for e in f.evidence}) == 2 and all(e.quote for e in f.evidence)


# ---------- 4 обязательных кейса ----------

def test_boilers_arithmetic():
    reqs = [R(0, 's0', 'котёл', 'тепловая мощность', '=', 0.1, 'МВт', k=3),
            R(1, 's1', 'котельная', 'суммарная тепловая мощность', '>=', 0.4, 'МВт', agg='total')]
    fs = check(reqs, SEGS)
    assert types(fs) == ['arithmetic'] and fs[0].severity == 'error' and two_quotes(fs[0])
    assert fs[0].calculation == '3 × 0,1 МВт = 0,3 МВт, требуется ≥ 0,4 МВт'


def test_boilers_arithmetic_mixed_units():
    reqs = [R(0, 's0', 'котёл', 'тепловая мощность', '=', 100, 'кВт', k=3),
            R(1, 's1', 'котельная', 'суммарная тепловая мощность', '>=', 0.4, 'МВт', agg='total')]
    fs = check(reqs, SEGS)
    assert types(fs) == ['arithmetic'] and '300 кВт' in fs[0].calculation and '400 кВт' in fs[0].calculation


def test_boilers_ok_when_enough():
    reqs = [R(0, 's0', 'котёл', 'тепловая мощность', '=', 0.15, 'МВт', k=3),
            R(1, 's1', 'котельная', 'суммарная тепловая мощность', '>=', 400, 'кВт', agg='total')]
    assert check(reqs, SEGS) == []


def test_los_capacity():
    reqs = [R(0, 's0', 'ЛОС', 'производительность', '=', 5.0, 'м3/сут'),
            R(1, 's1', 'локальные очистные сооружения', 'производительность', '=', 11.0, 'м³/сут')]
    fs = check(reqs, SEGS)
    assert types(fs) == ['value_mismatch'] and fs[0].severity == 'error' and two_quotes(fs[0])
    assert fs[0].calculation == '5 м3/сут vs 11 м³/сут'


def test_room_height():
    reqs = [R(0, 's0', 'здание', 'высота внутренних помещений', '>=', 2.70, 'м'),
            R(1, 's1', 'помещения', 'высота помещений', '>=', 2750, 'мм')]
    fs = check(reqs, SEGS)
    assert types(fs) == ['threshold_mismatch'] and fs[0].severity == 'error' and two_quotes(fs[0])
    assert fs[0].calculation == '≥ 2,7 м vs ≥ 2750 мм (= 2,75 м)'


def test_repair_days():
    reqs = [R(0, 's0', 'котельная', 'срок гарантийного ремонта', '<=', 20, 'календарных дней'),
            R(1, 's1', 'оборудование ЛОС', 'срок восстановления работоспособности', '<=', 14, 'рабочих дней')]
    fs = check(reqs, SEGS)
    assert types(fs) == ['unit_mismatch'] and two_quotes(fs[0])
    assert fs[0].title.startswith('Разночтение по единицам срока')
    assert '20 vs 19,6 кал. дн.' in fs[0].calculation


def test_repair_days_same_numbers_still_flagged():
    """14 рабочих ≈ 20 календарных, но разные единицы на один параметр — всё равно отдельное замечание."""
    reqs = [R(0, 's0', 'котельная', 'срок гарантийного ремонта', '<=', 20, 'календарных дней'),
            R(1, 's1', 'котельная', 'срок гарантийного ремонта', '<=', 14, 'рабочих дней')]
    assert types(check(reqs, SEGS)) == ['unit_mismatch']


def test_all_four_together():
    reqs = [R(0, 's0', 'котёл', 'тепловая мощность', '=', 0.1, 'МВт', k=3),
            R(1, 's1', 'котельная', 'суммарная тепловая мощность', '>=', 0.4, 'МВт', agg='total'),
            R(2, 's2', 'ЛОС', 'производительность', '=', 5.0, 'м3/сут'),
            R(3, 's3', 'локальные очистные сооружения', 'производительность', '=', 11.0, 'м³/сут'),
            R(4, 's4', 'здание', 'высота внутренних помещений', '>=', 2.70, 'м'),
            R(5, 's5', 'помещения', 'высота помещений', '>=', 2750, 'мм'),
            R(6, 's6', 'котельная', 'срок гарантийного ремонта', '<=', 20, 'календарных дней'),
            R(7, 's7', 'оборудование ЛОС', 'срок восстановления работоспособности', '<=', 14, 'рабочих дней')]
    fs = check(reqs, SEGS)
    assert types(fs) == ['arithmetic', 'threshold_mismatch', 'unit_mismatch', 'value_mismatch']
    assert all(two_quotes(f) and f.calculation and f.source == 'solver' for f in fs)


# ---------- пересечение интервалов (CHK-05) ----------

def test_invalid_range_single():
    fs = check([R(0, 's0', 'стена', 'толщина утеплителя', 'range', 150, 'мм', vmax=114)], SEGS)
    assert types(fs) == ['value_mismatch'] and fs[0].severity == 'error' and 'минимум больше максимума' in fs[0].title
    assert len(fs[0].evidence) == 1


def test_incompatible_bounds():
    reqs = [R(0, 's0', 'стена', 'толщина утеплителя', '>=', 150, 'мм'),
            R(1, 's1', 'стена', 'толщина утеплителя', '<=', 0.114, 'м')]
    fs = check(reqs, SEGS)
    assert types(fs) == ['threshold_mismatch'] and 'Взаимоисключающие' in fs[0].title and two_quotes(fs[0])


def test_strict_bounds_touching():
    reqs = [R(0, 's0', 'котёл', 'температура воды', '>', 95, '°С'),
            R(1, 's1', 'котёл', 'температура воды', '<=', 95, '°С')]
    assert types(check(reqs, SEGS)) == ['threshold_mismatch']


def test_disjoint_ranges():
    reqs = [R(0, 's0', 'котёл', 'температура воды', 'range', 70, '°С', vmax=95),
            R(1, 's1', 'котёл', 'температура воды', 'range', 100, '°С', vmax=115)]
    fs = check(reqs, SEGS)
    assert types(fs) == ['threshold_mismatch'] and 'Взаимоисключающие' in fs[0].title


def test_exact_outside_range():
    reqs = [R(0, 's0', 'котёл', 'температура воды на выходе', '=', 110, '°С'),
            R(1, 's1', 'котёл', 'температура воды на выходе', 'range', 70, '°С', vmax=95)]
    assert types(check(reqs, SEGS)) == ['value_mismatch']


def test_interval_math():
    assert intersects(interval('>=', 5, None), interval('<=', 5, None))
    assert not intersects(interval('>', 5, None), interval('<=', 5, None))
    assert not intersects(interval('>=', 5, None), interval('<', 5, None))
    assert intersects(interval('range', 1, 3), interval('range', 3, 4))
    assert not intersects(interval('=', 2, None), interval('range', 3, 4))


# ---------- единицы (pint + словарь) ----------

@pytest.mark.parametrize('value, unit, canon, dim', [
    (0.1, 'МВт', 100, 'power'), (1, 'Гкал/ч', 1163, 'power'), (2750, 'мм', 2.75, 'length'),
    (1, 'куб/сут', 1, 'flow'), (1, 'м³/ч', 24, 'flow'), (1, 'л/с', 86.4, 'flow'),
    (1, 'кгс/см2', 98.0665, 'pressure'), (2, 'кН/м2', 2, 'pressure'), (24, 'месяца', 730.5, 'duration'),
    (5, 'лет', 1826.25, 'duration'), (5, 'л', 0.005, 'volume'), (1, 'MPa', 1000, 'pressure'),
])
def test_units(value, unit, canon, dim):
    v, q = to_canon(value, unit)
    assert q.dim == dim and v == pytest.approx(canon)


def test_unit_kinds():
    assert to_canon(14, 'рабочих дней')[1].kind == 'working'
    assert to_canon(20, 'календарных дней')[1].kind == 'calendar'
    assert to_canon(5, 'попугаев')[1].dim == 'other'


# ---------- группировка ----------

def test_grouping():
    reqs = [R(0, 's0', 'ЛОС', 'производительность', '=', 5.0, 'м3/сут'),
            R(1, 's1', 'локальные очистные сооружения', 'производительность', '=', 11.0, 'м³/сут'),
            R(2, 's2', 'здание', 'высота внутренних помещений', '>=', 2.70, 'м'),
            R(3, 's3', 'помещения', 'высота помещений', '>=', 2750, 'мм'),
            R(4, 's4', 'маркировочная табличка', 'высота установки', '>=', 1800, 'мм')]
    groups = {frozenset(r.req_id for r in g.reqs) for g in group_requirements(reqs, SEGS)}
    assert groups == {frozenset({'r0', 'r1'}), frozenset({'r2', 'r3'})}


def test_grouping_embeddings_confirm_close_wording():
    """bge-m3 склеивает близкие формулировки только при частичном совпадении слов параметра."""
    reqs = [R(0, 's0', 'котёл', 'температура воды на выходе из котла', '<=', 95, '°С'),
            R(1, 's1', 'котёл', 'температура теплоносителя на выходе', '<=', 105, '°С')]
    assert check(reqs, SEGS) == []
    emb = {'r0': [1.0, 0.0, 0.1], 'r1': [1.0, 0.02, 0.1]}
    assert types(check(reqs, SEGS, emb)) == ['threshold_mismatch']


# ---------- нет ложных срабатываний ----------

def test_no_false_positive_unrelated():
    reqs = [R(0, 's0', 'маркировочная табличка', 'высота установки', '>=', 1800, 'мм'),
            R(1, 's1', 'здание', 'высота помещений', '>=', 2.7, 'м'),
            R(2, 's2', 'щебень', 'толщина подсыпки', '>=', 100, 'мм'),
            R(3, 's3', 'товар', 'срок эксплуатации', '>=', 15, 'лет'),
            R(4, 's4', 'ЛОС', 'подводимая мощность', '=', 20, 'кВт')]
    assert check(reqs, SEGS) == []


NON_CONTRADICTING = [
    # то же значение в других единицах
    ('высота', ('здание', 'высота помещений', '>=', 2.7, 'м'), ('помещения', 'высота помещений', '>=', 2700, 'мм')),
    ('ЛОС м3/ч', ('ЛОС', 'производительность', '=', 24, 'м3/сут'), ('ЛОС', 'производительность', '=', 1, 'м3/ч')),
    ('Гкал', ('котельная', 'тепловая мощность', '=', 1, 'Гкал/ч'), ('котельная', 'тепловая мощность', '=', 1163, 'кВт')),
    ('давление', ('котёл', 'рабочее давление', '<=', 6, 'кгс/см2'), ('котёл', 'рабочее давление', '<=', 588.399, 'кПа')),
    # совместимые границы и уточнения
    ('мин и макс', ('здание', 'высота помещений', '>=', 2.7, 'м'), ('здание', 'высота помещений', '<=', 3.5, 'м')),
    ('граница касается', ('котёл', 'температура воды', '>=', 95, '°С'), ('котёл', 'температура воды', '<=', 95, '°С')),
    ('значение в пороге', ('здание', 'высота помещений', '=', 2.8, 'м'), ('здание', 'высота помещений', '>=', 2.7, 'м')),
    ('значение в диапазоне', ('котёл', 'температура воды', '=', 80, '°С'), ('котёл', 'температура воды', 'range', 70, '°С', 95)),
    ('диапазон в пороге', ('котёл', 'температура воды', '>=', 70, '°С'), ('котёл', 'температура воды', 'range', 70, '°С', 95)),
    ('одинаковые диапазоны', ('котёл', 'температура воды', 'range', 70, '°С', 95), ('котёл', 'температура воды', 'range', 70, '°С', 95)),
    # одни и те же единицы срока
    ('кал. и кал.', ('котельная', 'срок ремонта', '<=', 20, 'календарных дней'), ('ЛОС', 'срок ремонта', '<=', 20, 'календарных дней')),
    ('гарантия и ремонт', ('ЛОС', 'гарантийный срок', '>=', 5, 'лет'), ('котельная', 'срок ремонта', '<=', 20, 'календарных дней')),
    # похожие слова, но разные параметры
    ('стены и кровля', ('здание', 'толщина утеплителя стен', '>=', 150, 'мм'), ('здание', 'толщина утеплителя кровли', '>=', 200, 'мм')),
    ('пятидневка и сутки', ('климат', 'температура наиболее холодной пятидневки', '=', -50, '°С'),
     ('климат', 'температура наиболее холодных суток', '=', -52, '°С')),
    ('разные объекты', ('котёл', 'мощность', '=', 100, 'кВт'), ('насос', 'мощность', '<=', 1.5, 'кВт')),
    ('снег и ветер', ('климат', 'вес снегового покрова', '=', 2.0, 'кН/м2'), ('климат', 'ветровое давление', '=', 0.38, 'кПа')),
    ('тепловая и электрическая', ('котельная', 'тепловая мощность', '=', 400, 'кВт'),
     ('котельная', 'электрическая мощность', '=', 20, 'кВт')),
    ('разные размерности', ('ЛОС', 'производительность', '=', 5, 'м3/сут'), ('ЛОС', 'производительность', '=', 11, 'м3')),
    # хватает мощности по составу
    ('2 насоса по 1,5', ('насос', 'мощность', '<=', 1.5, 'кВт', 2, 'each'), ('насосы', 'суммарная мощность', '<=', 3, 'кВт', 1, 'total')),
]


@pytest.mark.parametrize('name, a, b', NON_CONTRADICTING, ids=[x[0] for x in NON_CONTRADICTING])
def test_no_false_positive_pairs(name, a, b):
    def mk(i, t):
        obj, par, op, v, unit, *rest = t
        vmax = rest[0] if op == 'range' and rest else None
        k, agg = (rest[0], rest[1]) if op != 'range' and rest else (1, 'each')
        return R(i, f's{i}', obj, par, op, v, unit, k=k, agg=agg, vmax=vmax)
    assert check([mk(0, a), mk(1, b)], SEGS) == []


def test_same_section_not_compared():
    segs = [seg(0, 'a.docx', section='Утеплитель'), seg(1, 'a.docx', section='Утеплитель')]
    reqs = [R(0, 's0', 'здание', 'толщина утеплителя', '>=', 150, 'мм'),
            R(1, 's1', 'здание', 'толщина утеплителя', '>=', 200, 'мм')]
    assert check(reqs, segs) == []


def test_warranty_mismatch_different_wording_and_objects():
    reqs = [R(0, 's0', 'котельная', 'гарантийный срок', '=', 24, 'месяцев'),
            R(1, 's1', 'оборудование ЛОС', 'срок гарантии оборудования', '>=', 5, 'лет')]
    fs = check(reqs, SEGS)
    assert types(fs) == ['value_mismatch'] and fs[0].severity == 'error'


def test_warranty_mismatch_caught_in_same_section():
    segs = [seg(0, 'a.docx', section='5. Гарантии'), seg(1, 'a.docx', section='5. Гарантии')]
    reqs = [R(0, 's0', 'оборудование', 'гарантийный срок', '=', 24, 'месяцев'),
            R(1, 's1', 'оборудование', 'гарантийный срок', '=', 60, 'месяцев')]
    fs = check(reqs, segs)
    assert types(fs) == ['value_mismatch'] and fs[0].severity == 'error'


def test_range_exceeding_bound_flagged():
    reqs = [R(0, 's0', 'котельная', 'срок ремонта', 'range', 20, 'календарных дней', vmax=30),
            R(1, 's1', 'котельная', 'срок ремонта', '<=', 25, 'календарных дней')]
    fs = check(reqs, SEGS)
    assert types(fs) == ['threshold_mismatch'] and 'Диапазон выходит за порог' in fs[0].title


def test_different_ranges_flagged():
    reqs = [R(0, 's0', 'котёл', 'температура воды', 'range', 70, '°С', vmax=95),
            R(1, 's1', 'котёл', 'температура воды', 'range', 75, '°С', vmax=100)]
    fs = check(reqs, SEGS)
    assert types(fs) == ['threshold_mismatch'] and 'Разные диапазоны' in fs[0].title
