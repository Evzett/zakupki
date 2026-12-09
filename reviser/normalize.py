"""Нормализованный текст сегмента — для поиска и сравнения значений.

``Segment.text`` остаётся дословным (его цитируем в замечаниях и комментариях),
а ``Segment.norm`` выравнивает то, что мешает найти одно и то же значение:

* числительное прописью в скобках: «20 (двадцати) календарных дней» → «20 календарных дней»;
* латинские буквы-двойники в русских словах: «Eмкости», «Pасчетная» (E, P — латиница);
* верхние индексы и варианты записи: «м³» → «м3», неразрывные пробелы, длинные тире.
"""
from __future__ import annotations

import re

_LAT2CYR = str.maketrans(
    "ABCEHKMOPTXYaceopxy",
    "АВСЕНКМОРТХУасеорху",
)
_WORD = re.compile(r"[A-Za-zА-Яа-яЁё]+")
_HAS_LAT = re.compile(r"[A-Za-z]")
_HAS_CYR = re.compile(r"[А-Яа-яЁё]")

_CHARS = str.maketrans({
    " ": " ", " ": " ", " ": " ", " ": " ", "​": "", "­": "",
    "²": "2", "³": "3", "–": "-", "—": "-", "−": "-", "‑": "-",
    "«": '"', "»": '"', "“": '"', "”": '"', "„": '"',
})

# «(двадцати)», «(двадцать четыре)», «(одно)» — только слова-числительные
_NUM_STEM = (
    r"(?:нол|нул|один|одн|перв|дв|втор|тр|четыр|четвер|пят|шест|сем|седьм|восем|восьм|девят|"
    r"десят|сорок|сорок|девяност|сто|ста|сот|тысяч|полутор|полтор)[а-яё]*"
)
_NUM_IN_WORDS = re.compile(
    rf"(?<=\d)\s*\(\s*{_NUM_STEM}(?:[\s-]+(?:и\s+)?{_NUM_STEM})*\s*\)", re.I
)
_SPACES = re.compile(r"\s+")


def _fix_homoglyphs(m: re.Match) -> str:
    w = m.group(0)
    if _HAS_LAT.search(w) and _HAS_CYR.search(w):
        fixed = w.translate(_LAT2CYR)
        if not _HAS_LAT.search(fixed):  # слово стало чисто русским — значит, были двойники
            return fixed
    return w


def normalize(text: str) -> str:
    t = text.translate(_CHARS)
    t = _WORD.sub(_fix_homoglyphs, t)
    t = _NUM_IN_WORDS.sub("", t)
    return _SPACES.sub(" ", t).strip()
