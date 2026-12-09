"""4 обязательных противоречия кейса на фиксированных требованиях (без LLM) + отсутствие ложных."""
from reviser.checkers.solver import check
from reviser.contracts import Loc, Requirement, Segment


def seg(i, file, text):
    return Segment(segment_id=f's{i}', file=file, loc=Loc(kind='para', para=i), text=text)


def R(i, sid, obj, par, op, v, unit, k=1, agg='each', vmax=None):
    return Requirement(req_id=f'r{i}', segment_id=sid, object=obj, parameter=par, operator=op, value=v,
                       value_max=vmax, unit=unit, multiplier=k, aggregate=agg, quote=f'{par} {v} {unit}')


SEGS = [seg(i, f'f{i % 2}.docx', 't') for i in range(12)]


def types(fs):
    return sorted(f.type for f in fs)


def test_boilers_arithmetic():
    reqs = [R(0, 's0', 'котёл', 'тепловая мощность', '=', 0.1, 'МВт', k=3),
            R(1, 's1', 'котельная', 'суммарная тепловая мощность', '>=', 0.4, 'МВт', agg='total')]
    fs = check(reqs, SEGS)
    assert types(fs) == ['arithmetic'] and '0,3' in fs[0].calculation


def test_boilers_ok_when_enough():
    reqs = [R(0, 's0', 'котёл', 'тепловая мощность', '=', 0.15, 'МВт', k=3),
            R(1, 's1', 'котельная', 'суммарная тепловая мощность', '>=', 400, 'кВт', agg='total')]
    assert check(reqs, SEGS) == []


def test_los_capacity():
    reqs = [R(0, 's0', 'ЛОС', 'производительность', '=', 5.0, 'м3/сут'),
            R(1, 's1', 'локальные очистные сооружения', 'производительность', '=', 11.0, 'м³/сут')]
    assert types(check(reqs, SEGS)) == ['value_mismatch']


def test_room_height():
    reqs = [R(0, 's0', 'здание', 'высота внутренних помещений', '>=', 2.70, 'м'),
            R(1, 's1', 'помещения', 'высота помещений', '>=', 2750, 'мм')]
    assert types(check(reqs, SEGS)) == ['threshold_mismatch']


def test_repair_days():
    reqs = [R(0, 's0', 'котельная', 'срок гарантийного ремонта', '<=', 20, 'календарных дней'),
            R(1, 's1', 'оборудование ЛОС', 'срок восстановления работоспособности', '<=', 14, 'рабочих дней')]
    assert types(check(reqs, SEGS)) == ['unit_mismatch']


def test_no_false_positive_unrelated():
    reqs = [R(0, 's0', 'маркировочная табличка', 'высота установки', '>=', 1800, 'мм'),
            R(1, 's1', 'здание', 'высота помещений', '>=', 2.7, 'м'),
            R(2, 's2', 'щебень', 'толщина подсыпки', '>=', 100, 'мм'),
            R(3, 's3', 'товар', 'срок эксплуатации', '>=', 15, 'лет'),
            R(4, 's4', 'ЛОС', 'подводимая мощность', '=', 20, 'кВт')]
    assert check(reqs, SEGS) == []
