"""Нормализация единиц: (размерность, множитель к канонической единице, подтип).

Подтип нужен для сроков: «календарные» и «рабочие» дни — одна размерность, но разные единицы;
сравнивать их можно только с оговоркой (1 рабочий день ≈ 7/5 календарного).
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Q:
    dim: str            # power | flow | length | area | volume | pressure | temperature | duration | mass | count | other
    factor: float       # к канонической: кВт, м3/сут, м, м2, м3, кПа, °C, сутки, т, шт
    kind: str = ''      # для duration: calendar | working | unspecified
    canon: str = ''


RULES: list[tuple[str, Q]] = [
    (r'^гкал/?ч', Q('power', 1163.0, canon='кВт')),
    (r'^мвт', Q('power', 1000.0, canon='кВт')),
    (r'^квт', Q('power', 1.0, canon='кВт')),
    (r'^вт\b', Q('power', 0.001, canon='кВт')),
    (r'^(м3|м³|куб\.?\s*м|куб)\s*/\s*сут', Q('flow', 1.0, canon='м3/сут')),
    (r'^(м3|м³|куб\.?\s*м)\s*/\s*ч', Q('flow', 24.0, canon='м3/сут')),
    (r'^л\s*/\s*с', Q('flow', 86.4, canon='м3/сут')),
    (r'^кн/м2|^кн/м²', Q('pressure', 1.0, canon='кПа')),
    (r'^мпа', Q('pressure', 1000.0, canon='кПа')),
    (r'^кпа', Q('pressure', 1.0, canon='кПа')),
    (r'^па\b', Q('pressure', 0.001, canon='кПа')),
    (r'^(°\s*с|°c|градус)', Q('temperature', 1.0, canon='°C')),
    (r'^мм', Q('length', 0.001, canon='м')),
    (r'^см', Q('length', 0.01, canon='м')),
    (r'^км', Q('length', 1000.0, canon='м')),
    (r'^(м2|м²|кв\.?\s*м)', Q('area', 1.0, canon='м2')),
    (r'^(м3|м³|куб\.?\s*м)$', Q('volume', 1.0, canon='м3')),
    (r'^м\b|^м$|^метр', Q('length', 1.0, canon='м')),
    (r'^календарн', Q('duration', 1.0, 'calendar', 'календарных дней')),
    (r'^рабоч', Q('duration', 1.0, 'working', 'рабочих дней')),
    (r'^(дн|день|дней|дня|сут)', Q('duration', 1.0, 'unspecified', 'дней')),
    (r'^(час|ч\b|ч$)', Q('duration', 1 / 24, 'unspecified', 'дней')),
    (r'^мес', Q('duration', 30.4375, 'unspecified', 'дней')),
    (r'^(лет|год|г\.?$)', Q('duration', 365.25, 'unspecified', 'дней')),
    (r'^т$|^тонн', Q('mass', 1.0, canon='т')),
    (r'^кг', Q('mass', 0.001, canon='т')),
    (r'^(шт|ед)', Q('count', 1.0, canon='шт')),
]


def parse_unit(unit: str) -> Q:
    u = unit.strip().lower().replace('ё', 'е')
    u = re.sub(r'\s+', ' ', u)
    for rx, q in RULES:
        if re.search(rx, u):
            return q
    return Q('other', 1.0, canon=unit)


def to_canon(value: float, unit: str) -> tuple[float, Q]:
    q = parse_unit(unit)
    if q.dim == 'temperature':
        return value, q
    return value * q.factor, q


def fmt(v: float) -> str:
    s = f'{v:.6g}'.replace('.', ',')
    return s
