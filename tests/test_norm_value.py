"""ZAKUP-20: сверка значений ТЗ с нормами ГОСТ/СП + офлайн-поведение статусов НПА (ZAKUP-64)."""
from __future__ import annotations

from reviser.checkers import norms_status
from reviser.checkers.norm_value import check_norm_values
from reviser.contracts import Loc, NormRef, Requirement, Segment


def _seg(text: str, section: str = '') -> Segment:
    return Segment(segment_id='tz#p0', file='tz.docx', section=section,
                   loc=Loc(kind='para', para=0), text=text)


def _req(parameter: str, op: str, value: float, unit: str, obj: str = 'котельная') -> Requirement:
    return Requirement(req_id='r0', segment_id='tz#p0', object=obj, parameter=parameter,
                       operator=op, value=value, unit=unit, quote=f'{parameter} {value} {unit}')


SP131 = NormRef(code='СП 131.13330.2020', type='SP', mentions=['tz#p0'], raw=['СП 131.13330.2020'])


def test_temperature_mismatch_is_error():
    seg = _seg('Расчётная температура наружного воздуха для посёлка Хета принята минус 50 °С по СП 131.13330.2020.')
    r = _req('расчётная температура наружного воздуха', '=', -50, '°С')
    fs = check_norm_values([r], [SP131], [seg])
    assert len(fs) == 1
    f = fs[0]
    assert f.type == 'norm_value' and f.severity == 'error'
    assert 'СП 131.13330' in f.title
    assert len(f.evidence) == 2 and 'минус 52' in f.evidence[1].quote  # цитата НПА реальная, не выдуманная


def test_temperature_conforms_is_review():
    seg = _seg('Расчётная температура наружного воздуха для посёлка Хета принята минус 55 °С по СП 131.13330.2020.')
    r = _req('расчётная температура наружного воздуха', '=', -55, '°С')
    fs = check_norm_values([r], [SP131], [seg])
    assert len(fs) == 1 and fs[0].severity == 'review' and 'соответствует' in fs[0].title


def test_no_norm_reference_no_check():
    seg = _seg('Высота помещений не менее 2,7 м.')      # нет ссылки на НПА рядом
    r = _req('высота помещений', '>=', 2.7, 'м')
    assert check_norm_values([r], [], [seg]) == []


def test_could_not_verify_when_norm_missing():
    # ссылка на известный НПА есть, но нормы под этот параметр в каталоге нет -> «не удалось сверить»
    seg = _seg('Коэффициент надёжности принят 1,1 согласно СП 131.13330.2020.')
    r = _req('коэффициент надёжности', '=', 1.1, '')
    fs = check_norm_values([r], [SP131], [seg])
    assert len(fs) == 1 and fs[0].severity == 'review' and 'не удалось сверить' in fs[0].title


def test_norms_status_offline_does_not_hang(tmp_path, monkeypatch):
    monkeypatch.setattr(norms_status.config, 'CACHE_DIR', tmp_path)
    monkeypatch.setattr(norms_status, '_reachable', lambda *a, **k: False)   # сети нет
    n = NormRef(code='СНиП 99-99-1999', type='SNIP', status='unchecked')
    import time
    t0 = time.perf_counter()
    out = norms_status.check_status([n], online=True)
    assert time.perf_counter() - t0 < 1.0                # не ждём таймауты сети
    assert out[0].status == 'unchecked'                  # без сети остаётся непроверенным, падения нет
