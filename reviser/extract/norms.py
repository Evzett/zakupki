"""Regex-извлечение ссылок на НПА и нормализация обозначений.

Покрывает ГОСТ, ГОСТ Р, ГОСТ Р ИСО, СП (13130, 13330, старые 41-101-95 и т. п.), СНиП, СанПиН, СО, ПУЭ,
федеральные законы (N 384-ФЗ), постановления Правительства, приказы. Отдельно помечает неполные
обозначения: СП без года, «№ 261» без «-ФЗ», «ПУЭ 6-ое и 7-ое издания».
"""
from __future__ import annotations

import re
from collections import OrderedDict

from ..contracts import NormRef, Segment

DASH = r'[\-–—]'
PATTERNS = [
    ('GOST_R', re.compile(rf'ГОСТ\s+Р\s+(?:ИСО\s+|МЭК\s+|ЕН\s+)?(\d+(?:\.\d+)*)\s*{DASH}\s*(\d{{2,4}})', re.I)),
    ('GOST', re.compile(rf'ГОСТ\s+(?!Р\s)(\d+(?:\.\d+)*)\s*{DASH}\s*(\d{{2,4}})', re.I)),
    ('SP', re.compile(r'СП\s+(\d+(?:\.\d+)+)\.(\d{4})\b')),                       # СП 20.13330.2016
    ('SP', re.compile(rf'СП\s+(\d+{DASH}\d+)\s*{DASH}\s*(\d{{2,4}})')),          # СП 41-104-2000
    ('SP_NOYEAR', re.compile(r'СП\s+(\d+\.\d{5})(?![\.\d])')),                     # СП 4.13130 без года
    ('SNIP', re.compile(rf'СНиП\s+([\dIVX]+(?:[\.\-–]\d+)*)\s*{DASH}\s*(\d{{2,4}})')),
    ('SANPIN', re.compile(r'СанПиН\s+([\d\.]+)(?:\s*' + DASH + r'\s*(\d{2,4}))?')),
    ('SO', re.compile(rf'СО\s+(\d+(?:{DASH}\d+)*\.\d+(?:\.\d+)*)\s*{DASH}\s*(\d{{4}})')),
    ('FZ', re.compile(r'(?:N|№)\s*(\d+)\s*' + DASH + r'\s*ФЗ')),
    ('FZ_NOSUFFIX', re.compile(r'Федеральн\w+\s+закон\w*\s+от\s+[^«"]{4,30}?(?:N|№)\s*(\d+)(?!\s*' + DASH + r'\s*ФЗ)\s*[«"]')),
    ('PP', re.compile(r'Постановлени\w+\s+Правительства\s+(?:РФ|Российской\s+Федерации)\s+от\s+([\d\.]+\s*(?:г\.?)?|\d+\s+\w+\s+\d{4}\s*г?\.?)\s*(?:N|№)\s*(\d+)', re.I)),
    ('PUE', re.compile(r'ПУЭ|Правила\s+устройства\s+электроустановок')),
]


def _code(kind: str, m: re.Match) -> str:
    g = m.groups()
    if kind == 'GOST_R':
        return f'ГОСТ Р {g[0]}-{g[1]}'
    if kind == 'GOST':
        return f'ГОСТ {g[0]}-{g[1]}'
    if kind == 'SP':
        sep = '.' if '.' in g[0] else '-'
        return f'СП {g[0]}{sep}{g[1]}'
    if kind == 'SP_NOYEAR':
        return f'СП {g[0]}'
    if kind == 'SNIP':
        return f'СНиП {g[0]}-{g[1]}'
    if kind == 'SANPIN':
        return f'СанПиН {g[0]}' + (f'-{g[1]}' if g[1] else '')
    if kind == 'SO':
        return f'СО {g[0]}-{g[1]}'
    if kind in ('FZ', 'FZ_NOSUFFIX'):
        return f'{g[0]}-ФЗ'
    if kind == 'PP':
        return f'ПП РФ № {g[1]}'
    if kind == 'PUE':
        return 'ПУЭ'
    return m.group(0)


NOTES = {
    'SP_NOYEAR': 'обозначение без года редакции — неясно, какая редакция применяется',
    'FZ_NOSUFFIX': 'номер закона без «-ФЗ» — неполное обозначение',
    'PUE': 'проверить, какое издание имеется в виду (указать конкретное издание ПУЭ)',
}
PUE_DUAL = re.compile(r'6[\-\s]*(?:о?е|го)?\s*и\s*7[\-\s]*(?:о?е|го)?\s*изд', re.I)
PUE_SINGLE = re.compile(r'(?<!и\s)\b[67][\-\s]*(?:о?е|го|м)?\s*изд', re.I)


def _is_sp_title(text: str, pos: int) -> bool:
    before = text[max(0, pos - 160):pos]
    return bool(re.search(r'[Аа]ктуализированн\w* редакци\w*\s*$', before)) or bool(
        re.search(r'СП\s+\d+\.\d+\.\d{4}[^;—]{0,120}$', before))


def _note_for(kind: str, text: str, pos: int) -> str | None:
    if kind == 'PUE':
        window = text[max(0, pos - 40):pos + 80]
        if PUE_DUAL.search(window):
            return 'проверить, какое издание имеется в виду (в ТЗ встречается «6-ое и 7-ое издания»)'
        if PUE_SINGLE.search(window):
            return None
        return NOTES['PUE']
    return NOTES.get(kind)


def extract_norms(segments: list[Segment]) -> list[NormRef]:
    refs: 'OrderedDict[str, NormRef]' = OrderedDict()
    for s in segments:
        taken: list[tuple[int, int]] = []
        for kind, rx in PATTERNS:
            for m in rx.finditer(s.text):
                if any(a <= m.start() < b for a, b in taken):
                    continue
                taken.append(m.span())
                code = _code(kind, m)
                if kind == 'SNIP' and _is_sp_title(s.text, m.start()):
                    continue                # «СП 131.13330.2025 … Актуализированная редакция СНиП 23-01-99» — часть названия СП
                note = _note_for(kind, s.text, m.start())
                ref = refs.setdefault(code, NormRef(code=code, type=kind.replace('_NOYEAR', '').replace('_NOSUFFIX', ''),
                                                    note=note))
                if note and not ref.note:
                    ref.note = note
                if s.segment_id not in ref.mentions:
                    ref.mentions.append(s.segment_id)
                if m.group(0) not in ref.raw:
                    ref.raw.append(m.group(0))
    return list(refs.values())
