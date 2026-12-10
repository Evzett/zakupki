"""Правила без модели для того, что модель находит нестабильно (разбор «Хеты», docs/models-full-package.md):

1. пустой пункт перечня: «10. СП 4.13130 …», следом «11» — и ничего;
2. обозначение без расшифровки: строка «С –»;
3. закон с устаревшей датой редакции: «Водный кодекс … редакция от 02.07.2021»;
4. недействующие документы, названные словами без шифра (справочник ниже), и «документ вместе с его заменой»;
5. редакция СП новее или старше, чем в справочнике действующих редакций.

Справочники маленькие и ручные: ZAKUP-124 — вынести в reviser/checkers/norms_registry.json и пополнять.
"""
from __future__ import annotations

import datetime as dt
import re

from ..contracts import Evidence, Finding, NormRef, Segment

NAMED = [  # (как ищем, что это, чем заменён)
    (r'правил\w*\s+устройства\s+и\s+безопасной\s+эксплуатации\s+паровых\s+котлов',
     'ПБ 10-574-03 (Правила устройства и безопасной эксплуатации паровых и водогрейных котлов)',
     'ФНП «Правила промышленной безопасности при использовании оборудования, работающего под избыточным давлением» '
     '(приказ Ростехнадзора от 15.12.2020 № 536)', r'\b536\b'),
    (r'правил\w*\s+устройства\s+и\s+безопасной\s+эксплуатации\s+сосудов',
     'ПБ 03-576-03 (сосуды под давлением)', 'приказ Ростехнадзора от 15.12.2020 № 536', r'\b536\b'),
    (r'правил\w*\s+устройства\s+и\s+безопасной\s+эксплуатации\s+трубопроводов\s+пара',
     'ПБ 10-573-03 (трубопроводы пара и горячей воды)', 'приказ Ростехнадзора от 15.12.2020 № 536', r'\b536\b'),
    (r'правил\w*\s+устройства\s+и\s+безопасной\s+эксплуатации\s+грузоподъ[её]мных\s+кранов',
     'ПБ 10-382-00 (грузоподъёмные краны)', 'приказ Ростехнадзора от 26.11.2020 № 461', r'\b461\b'),
    (r'ППБ\s*01[\-–]03|правил\w*\s+пожарной\s+безопасности\s+в\s+Российской\s+Федерации',
     'ППБ 01-03', 'постановление Правительства РФ от 16.09.2020 № 1479', r'\b1479\b'),
    (r'25\.04\.2012\s*(?:г\.?)?\s*(?:N|№)\s*390',
     'постановление Правительства РФ от 25.04.2012 № 390 (Правила противопожарного режима)',
     'постановление Правительства РФ от 16.09.2020 № 1479', r'\b1479\b'),
]

# Действующие редакции сводов правил, которые чаще всего встречаются в ТЗ на строительство (на конец 2026 года).
SP_EDITIONS = {
    '1.13130': 2020, '2.13130': 2020, '3.13130': 2009, '4.13130': 2013, '7.13130': 2013, '12.13130': 2009,
    '17.13330': 2017, '20.13330': 2016, '25.13330': 2020, '30.13330': 2020, '45.13330': 2017, '50.13330': 2024,
    '52.13330': 2016, '60.13330': 2020, '61.13330': 2012, '68.13330': 2017, '70.13330': 2012, '73.13330': 2016,
    '89.13330': 2016, '118.13330': 2022, '131.13330': 2020,
}

LIST_ITEM = re.compile(r'^\s*(\d{1,3})[.)]?\s*$')
UNDEFINED = re.compile(r'^\s*([A-ZА-ЯЁ][a-zа-яё]{0,2}\d?)\s*[–—\-]\s*$')
EDITION = re.compile(r'(?:в\s+)?редакци\w*\s+от\s+(\d{1,2})\.(\d{2})\.(\d{4})', re.I)
SP_CODE = re.compile(r'СП\s+(\d+\.\d{5})\.(\d{4})')


def _cell(sid: str) -> str:
    return re.sub(r'p\d+$', '', sid)


def _ev(s: Segment, quote: str | None = None) -> Evidence:
    return Evidence(segment_id=s.segment_id, file=s.file, section=s.section, quote=(quote or s.text)[:300])


def structure_findings(segments: list[Segment], norms: list[NormRef] | None = None,
                       today: dt.date | None = None) -> list[Finding]:
    today = today or dt.date.today()
    out: list[Finding] = []
    full = '\n'.join(s.text for s in segments)

    for prev, s in zip(segments, segments[1:]):
        m = LIST_ITEM.match(s.text)
        if m and prev.file == s.file and _cell(prev.segment_id) == _cell(s.segment_id):
            n = int(m.group(1))
            if re.match(rf'^\s*{n - 1}[.)]\s+\S', prev.text):
                out.append(Finding(finding_id='', type='missing_info', severity='review', source='rules',
                                   title=f'Пустой пункт {n} в перечне',
                                   evidence=[_ev(prev), _ev(s)],
                                   calculation=f'После пункта {n - 1} стоит номер {n} без текста',
                                   recommendation='Заполнить пункт или удалить номер'))

    for s in segments:
        m = UNDEFINED.match(s.text)
        if m:
            out.append(Finding(finding_id='', type='missing_info', severity='review', source='rules',
                               title=f'Обозначение «{m.group(1)}» без расшифровки', evidence=[_ev(s)],
                               calculation='После обозначения и тире текста нет',
                               recommendation=f'Расшифровать, что означает «{m.group(1)}»'))

    for s in segments:
        for m in EDITION.finditer(s.text):
            year = int(m.group(3))
            if year < today.year - 1:
                out.append(Finding(finding_id='', type='norm_status', severity='review', source='rules',
                                   title=f'Ссылка на редакцию от {m.group(1)}.{m.group(2)}.{year} — устарела',
                                   evidence=[_ev(s)],
                                   calculation=f'С {year} года закон мог меняться; на момент закупки действует другая редакция',
                                   recommendation='Ссылаться на закон без даты редакции («в действующей редакции»)'))

    for rx, what, repl, repl_rx in NAMED:
        hits = [s for s in segments if re.search(rx, s.text, re.I)]
        if not hits:
            continue
        together = bool(re.search(repl_rx, full))
        out.append(Finding(finding_id='', type='norm_status', severity='error', source='norm_checker',
                           title=f'{what}: не действует',
                           evidence=[_ev(h) for h in hits[:3]],
                           calculation=f'заменён: {repl}' + ('. Замена уже указана в этом же перечне — '
                                                             'старый документ лишний' if together else ''),
                           recommendation=f'Удалить ссылку на недействующий документ; применять {repl}'))

    seen: set[str] = set()
    for s in segments:
        for m in SP_CODE.finditer(s.text):
            num, year = m.group(1), int(m.group(2))
            cur = SP_EDITIONS.get(num)
            code = f'СП {num}.{year}'
            if not cur or year == cur or code in seen:
                continue
            seen.add(code)
            newer = year > cur
            out.append(Finding(finding_id='', type='norm_status', severity='review', source='norm_checker',
                               title=f'{code}: ' + ('такой редакции нет в нашем справочнике' if newer
                                                    else f'есть более новая редакция {cur} года'),
                               evidence=[_ev(s, m.group(0))],
                               calculation=f'Действующая редакция по справочнику — СП {num}.{cur}',
                               recommendation=('Проверить, утверждена ли эта редакция; если нет — указать '
                                               f'СП {num}.{cur}') if newer else f'Указать СП {num}.{cur}'))
    return out
