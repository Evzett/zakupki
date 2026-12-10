"""Нормализация единиц: свой словарь русских обозначений + пересчёт через pint.

Словарь отвечает на вопрос «что это за единица» (кВт, мм, м³/сут, «рабочих дней»…) и даёт её
обозначение в pint; pint делает сам пересчёт к канонической единице размерности (МВт → кВт,
мм → м, м³/ч → м³/сут, °F → °C со сдвигом нуля). Если обозначения нет в словаре, пробуем
разобрать его самим pint (kW, MPa, degC) и узнаём размерность по физической размерности.

Подтип нужен для сроков: «календарные» и «рабочие» дни — одна размерность, но разные единицы;
сравнивать их можно только с оговоркой (1 рабочий день ≈ 7/5 календарного), поэтому pint тут
считает оба как сутки, а разночтение ловит солвер по подтипу.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import pint

ureg = pint.UnitRegistry()
ureg.define('gigacalorie_it = 1e9 * international_calorie')

# Каноническая единица каждой размерности: (обозначение pint, как показываем в отчёте)
CANON = {
    'power': ('kW', 'кВт'),
    'flow': ('m**3/day', 'м3/сут'),
    'pressure': ('kPa', 'кПа'),
    'temperature': ('degC', '°C'),
    'length': ('m', 'м'),
    'area': ('m**2', 'м2'),
    'volume': ('m**3', 'м3'),
    'duration': ('day', 'дней'),
    'mass': ('t', 'т'),
    'count': ('dimensionless', 'шт'),
}


@dataclass(frozen=True)
class Q:
    dim: str            # power | flow | length | area | volume | pressure | temperature | duration | mass | count | other
    factor: float       # к канонической: кВт, м3/сут, м, м2, м3, кПа, °C, сутки, т, шт (для °C не используется)
    kind: str = ''      # для duration: calendar | working | unspecified
    canon: str = ''     # подпись канонической единицы
    pint: str = ''      # обозначение для pint; пусто — пересчёт не нужен/невозможен


# Свой словарь: regex по нормализованной записи -> (обозначение pint, размерность, подтип срока).
# Порядок важен: длинные и составные обозначения раньше коротких («м3/сут» раньше «м», «мм» раньше «м»).
RULES: list[tuple[str, str, str, str]] = [
    (r'^гкал\s*/\s*ч', 'gigacalorie_it/hour', 'power', ''),
    (r'^ккал\s*/\s*ч', 'international_calorie*1000/hour', 'power', ''),
    (r'^гвт', 'GW', 'power', ''),
    (r'^мвт', 'MW', 'power', ''),
    (r'^квт(?!\s*[·*\-]?\s*ч)', 'kW', 'power', ''),
    (r'^вт\b', 'W', 'power', ''),
    (r'^(м3|м³|куб\.?\s*м|куб)\s*/\s*(сут|сутки)', 'm**3/day', 'flow', ''),
    (r'^(м3|м³|куб\.?\s*м)\s*/\s*(ч|час)', 'm**3/hour', 'flow', ''),
    (r'^(м3|м³|куб\.?\s*м)\s*/\s*(с|сек)', 'm**3/s', 'flow', ''),
    (r'^л\s*/\s*(с|сек)', 'L/s', 'flow', ''),
    (r'^л\s*/\s*мин', 'L/min', 'flow', ''),
    (r'^л\s*/\s*(ч|час)', 'L/hour', 'flow', ''),
    (r'^л\s*/\s*сут', 'L/day', 'flow', ''),
    (r'^кгс\s*/\s*(см2|см²)', 'kgf/cm**2', 'pressure', ''),
    (r'^кгс\s*/\s*(м2|м²)', 'kgf/m**2', 'pressure', ''),
    (r'^кн\s*/\s*(м2|м²)', 'kN/m**2', 'pressure', ''),
    (r'^мпа', 'MPa', 'pressure', ''),
    (r'^кпа', 'kPa', 'pressure', ''),
    (r'^гпа', 'hPa', 'pressure', ''),
    (r'^па\b', 'Pa', 'pressure', ''),
    (r'^бар', 'bar', 'pressure', ''),
    (r'^атм', 'atm', 'pressure', ''),
    (r'^мм\s*рт', 'mmHg', 'pressure', ''),
    (r'^(°\s*с|°c|градус\w*\s*цельс|градус|град\.?\s*с|ºс)', 'degC', 'temperature', ''),
    (r'^(°\s*f|°f)', 'degF', 'temperature', ''),
    (r'^(мм2|мм²|кв\.?\s*мм)', 'mm**2', 'area', ''),
    (r'^(см2|см²|кв\.?\s*см)', 'cm**2', 'area', ''),
    (r'^(м2|м²|кв\.?\s*м)', 'm**2', 'area', ''),
    (r'^(га|гектар)', 'hectare', 'area', ''),
    (r'^(м3|м³|куб\.?\s*м)$', 'm**3', 'volume', ''),
    (r'^(л\.?|литр\w*)$', 'L', 'volume', ''),
    (r'^миллиметр', 'mm', 'length', ''),          # характеристики КТРУ пишут единицы словом
    (r'^сантиметр', 'cm', 'length', ''),
    (r'^километр', 'km', 'length', ''),
    (r'^килограмм', 'kg', 'mass', ''),
    (r'^мм', 'mm', 'length', ''),
    (r'^см', 'cm', 'length', ''),
    (r'^км', 'km', 'length', ''),
    (r'^м\b|^м$|^метр', 'm', 'length', ''),
    (r'^календарн', 'day', 'duration', 'calendar'),
    (r'^(рабоч|раб\.)', 'day', 'duration', 'working'),
    (r'^(дн|день|дней|дня|сут)', 'day', 'duration', 'unspecified'),
    (r'^(час|ч\b|ч$)', 'hour', 'duration', 'unspecified'),
    (r'^мин(ут|\b|$)', 'minute', 'duration', 'unspecified'),
    (r'^нед', 'week', 'duration', 'unspecified'),
    (r'^мес', 'month', 'duration', 'unspecified'),
    (r'^(лет|год|г\.?$)', 'year', 'duration', 'unspecified'),
    (r'^т$|^тонн', 't', 'mass', ''),
    (r'^кг', 'kg', 'mass', ''),
    (r'^грамм', 'g', 'mass', ''),               # «г» и «г.» — это год (правило сроков выше по списку)
    (r'^(шт|ед)', 'dimensionless', 'count', ''),
]


def _normalize(unit: str) -> str:
    u = unit.strip().lower().replace('ё', 'е')
    return re.sub(r'\s+', ' ', u)


def _q(expr: str, dim: str, kind: str = '') -> Q:
    target, label = CANON[dim]
    if dim in ('temperature', 'count'):
        factor = 1.0
    else:
        factor = float(ureg.Quantity(1.0, expr).to(target).magnitude)
    return Q(dim, factor, kind or ('unspecified' if dim == 'duration' else ''), label, expr)


def _dim_by_pint(expr: str) -> str | None:
    units = ureg.parse_units(expr)
    for dim, (target, _) in CANON.items():
        if dim != 'count' and units.dimensionality == ureg.parse_units(target).dimensionality:
            return dim
    return None


@lru_cache(maxsize=1024)
def parse_unit(unit: str) -> Q:
    u = _normalize(unit)
    for rx, expr, dim, kind in RULES:
        if re.search(rx, u):
            return _q(expr, dim, kind)
    try:                                            # запасной путь: обозначение, которое понимает сам pint
        dim = _dim_by_pint(unit.strip())
        if dim:
            return _q(unit.strip(), dim)
    except Exception:  # noqa: BLE001 — pint бросает разные исключения на непонятный текст
        pass
    return Q('other', 1.0, canon=unit)


def to_canon(value: float, unit: str) -> tuple[float, Q]:
    q = parse_unit(unit)
    if q.dim == 'temperature' and q.pint:
        return float(ureg.Quantity(value, q.pint).to('degC').magnitude), q
    return value * q.factor, q


def fmt(v: float) -> str:
    s = f'{v:.6g}'.replace('.', ',')
    return s
