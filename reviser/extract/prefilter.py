"""Предфильтр: в LLM уходят только сегменты, где есть число с единицей или сроком.

Выкидывает ссылки на НПА без требований («СП 20.13330.2016»), номера пунктов и телефоны.
Сокращает число запросов к LLM в разы.
"""
from __future__ import annotations

import re

UNIT = (r'(?:к?Вт|МВт|Гкал(?:/ч)?|кВА|В\b|А\b|м3/сут|м³/сут|куб\.?\s*м/сут|куб/сут|м3/ч|м³/ч|л/с|л/ч|'
        r'мм|см|м\b|м2|м²|м3|м³|км|кг|т\b|кН/м2|кН/м²|кПа|МПа|Па|°\s*С|°C|градус|'
        r'календарн\w*\s+дн\w*|рабоч\w*\s+дн\w*|дн(?:я|ей|ь)\b|сут(?:ок|ки)?\b|час\w*|мес(?:яц\w*)?\b|лет\b|год\w*|'
        r'%|шт\.?|ед\.?|чел\w*|dB|дБ)')
NUM = r'\d+(?:[.,]\d+)?'
NORM_CODE = re.compile(r'(?:ГОСТ|СП|СНиП|СанПиН|ПУЭ|СО)\s*(?:Р\s*)?[\d.\-–]+', re.I)
WORD_NUM = re.compile(r'\b(?:одн|дв|тр|четыр|пят|шест|сем|восем|девят|десят)\w*\b', re.I)
NUM_UNIT = re.compile(rf'{NUM}\s*(?:\([^)]{{1,30}}\)\s*)?{UNIT}', re.I)


def has_requirement(text: str) -> bool:
    cleaned = NORM_CODE.sub(' ', text)
    return bool(NUM_UNIT.search(cleaned))


# Характеристика из таблицы КТРУ, разложенная по ячейкам: «Вес перчатки, размер XS» / «>= 6» / «Грамм».
# Ни одна ячейка сама не проходит предфильтр, поэтому без склейки модель их не видела, а «Таблица сравнения»
# была пустой. Склеиваем в одну строку для модели; id — у ячейки со значением, её и подсвечиваем в документе.
VALUE_ONLY = re.compile(r'^\s*(?:(?:[<>]=?|≥|≤|от|до|не\s+(?:менее|более))\s*)?\d+(?:[.,]\d+)?'
                        r'(?:\s*(?:и|-|–|—)\s*(?:(?:[<>]=?|≥|≤|до)\s*)?\d+(?:[.,]\d+)?)?\s*$', re.I)
UNIT_WORD = re.compile(r'^\s*[А-Яа-яЁёA-Za-z%°²³/.\s]{1,25}\s*$')


def characteristic_rows(segments):
    """Синтетические сегменты «название: значение единица» для характеристик, разложенных по ячейкам."""
    from ..contracts import Segment
    out = []
    for i, s in enumerate(segments):
        if not VALUE_ONLY.match(s.text) or i == 0:
            continue
        name = segments[i - 1]
        if name.file != s.file or VALUE_ONLY.match(name.text) or not re.search(r'[А-Яа-яЁё]{3,}', name.text):
            continue
        unit = next((u for u in segments[i + 1:i + 3]
                     if u.file == s.file and UNIT_WORD.match(u.text) and not re.search(r'\d', u.text)), None)
        text = f'{name.text.strip()}: {s.text.strip()}' + (f' {unit.text.strip()}' if unit else '')
        out.append(Segment(**{**s.model_dump(), 'text': text}))
    return out
