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

from ..contracts import Evidence, FileStatus, Finding, NormRef, Segment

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

SUPPLIER = re.compile(r'\bпоставщик(?:а|у|ом|е)?\b', re.I)
CONTRACTOR = re.compile(r'\bподрядчик(?:а|у|ом|е)?\b', re.I)
CONTRACT_WORD = re.compile(r'\bконтракт(?:а|у|ом|е)?\b(?!\w*\s+систем)', re.I)
AGREEMENT_WORD = re.compile(
    r'\bдоговор(?:а|у|ом|е)?\b(?!\s+(?:субподряд|страхован|аренд|перевоз|энергоснаб|теплоснаб|водоснаб|купли))', re.I)
WARRANTY_REF = re.compile(r'в\s+(?:течение|период)\s+(?:действия\s+)?(?:срока\s+действия\s+)?гаранти\w*(?:\s+срока)?', re.I)
WARRANTY_NUM = re.compile(
    r'гарант\w*[^.;\n]{0,120}\b\d+\s*(?:\([^)]{1,30}\)\s*)?(?:месяц|мес\.?|лет|год\w*|дн|сут)'
    r'|\b\d+\s*(?:\([^)]{1,30}\)\s*)?(?:месяц|мес\.?|лет|год\w*)\s+[^.;\n]{0,60}гарант', re.I)
SPEC_REF = re.compile(r'(?:согласно|в\s+соответствии\s+со|указанн\w*\s+в|определен\w*\s+в|предусмотрен\w*\s+в)\s+спецификаци\w*', re.I)
SPEC_FILE = re.compile(r'спецификаци', re.I)
SPEC_HEADING = re.compile(r'^\s*(?:приложени\w*\s*(?:№\s*)?\d+(?:\.\d+)?\s*[.–\-:]?\s*)?спецификаци[яи]\b', re.I)
THIS_AGREEMENT = re.compile(r'\bнастоящ\w+\s+договор\w*\b', re.I)


def _cell(sid: str) -> str:
    return re.sub(r'p\d+$', '', sid)


def _ev(s: Segment, quote: str | None = None) -> Evidence:
    return Evidence(segment_id=s.segment_id, file=s.file, section=s.section, quote=(quote or s.text)[:300])


def structure_findings(segments: list[Segment], norms: list[NormRef] | None = None,
                       today: dt.date | None = None, files: list[FileStatus] | None = None) -> list[Finding]:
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

    # --- межфайловые терминологические противоречия и пропуски ---
    by_file: dict[str, list[Segment]] = {}
    for s in segments:
        by_file.setdefault(s.file, []).append(s)

    if len(by_file) >= 2:
        sup_files: list[tuple[str, Segment, int]] = []
        con_only: list[tuple[str, Segment, int]] = []
        for fname, fsegs in by_file.items():
            sup_hits = [s for s in fsegs if SUPPLIER.search(s.text)]
            con_hits = [s for s in fsegs if CONTRACTOR.search(s.text)]
            sup_cnt = sum(len(SUPPLIER.findall(s.text)) for s in sup_hits)
            con_cnt = sum(len(CONTRACTOR.findall(s.text)) for s in con_hits)
            if sup_cnt >= 2 and (con_cnt == 0 or sup_cnt >= max(3, con_cnt)):
                sup_files.append((fname, sup_hits[0], sup_cnt))
            elif con_cnt >= 2 and sup_cnt == 0:
                con_only.append((fname, con_hits[0], con_cnt))
        if sup_files and con_only:
            out.append(Finding(
                finding_id='', type='text_conflict', severity='warning', source='rules',
                title='Разное наименование исполнителя в файлах: «Поставщик» и «Подрядчик»',
                evidence=[_ev(sup_files[0][1]), _ev(con_only[0][1])],
                calculation=(f'{sup_files[0][0]}: «Поставщик» ({sup_files[0][2]} раз); '
                             f'{con_only[0][0]}: «Подрядчик» ({con_only[0][2]} раз)'),
                recommendation='Привести наименование стороны контракта к одному термину во всех файлах пакета'))

        ctr_only: list[tuple[str, Segment, int]] = []
        agr_files: list[tuple[str, Segment, int]] = []
        for fname, fsegs in by_file.items():
            ctr_hits = [s for s in fsegs if CONTRACT_WORD.search(s.text)]
            agr_hits = [s for s in fsegs if AGREEMENT_WORD.search(s.text)]
            this_agr = [s for s in fsegs if THIS_AGREEMENT.search(s.text)]
            ctr_cnt = sum(len(CONTRACT_WORD.findall(s.text)) for s in ctr_hits)
            agr_cnt = sum(len(AGREEMENT_WORD.findall(s.text)) for s in agr_hits)
            if (agr_cnt >= 2 and ctr_cnt == 0) or this_agr:
                agr_files.append((fname, (this_agr or agr_hits)[0], max(agr_cnt, len(this_agr))))
            elif ctr_cnt >= 2 and agr_cnt == 0:
                ctr_only.append((fname, ctr_hits[0], ctr_cnt))
        if ctr_only and agr_files:
            out.append(Finding(
                finding_id='', type='text_conflict', severity='warning', source='rules',
                title='Разный вид документа в файлах: «Контракт» и «Договор»',
                evidence=[_ev(ctr_only[0][1]), _ev(agr_files[0][1])],
                calculation=(f'{ctr_only[0][0]}: «Контракт» ({ctr_only[0][2]} раз); '
                             f'{agr_files[0][0]}: «Договор» ({agr_files[0][2]} раз)'),
                recommendation='Использовать единое наименование «Контракт» (44-ФЗ) во всех документах пакета'))

        # Ссылка на «Спецификацию», которой нет среди файлов и заголовков пакета
        spec_refs = [s for s in segments if SPEC_REF.search(s.text)]
        if spec_refs:
            all_names = set(by_file) | ({f.name for f in files} if files else set())
            has_spec = any(SPEC_FILE.search(fn) for fn in all_names) or any(
                SPEC_HEADING.match(s.text) and len(s.text.strip()) < 70 for s in segments
            )
            if not has_spec:
                out.append(Finding(
                    finding_id='', type='broken_xref', severity='warning', source='rules',
                    title='Ссылка на «Спецификацию», которой нет в пакете',
                    evidence=[_ev(s) for s in spec_refs[:3]],
                    calculation=f'Упомянута в {len(spec_refs)} месте(ах), но отдельного файла или раздела спецификации в пакете нет',
                    recommendation='Приложить «Спецификацию» к пакету или заменить ссылку на фактическое приложение ТЗ'))

    # Ссылка на гарантийный срок без указания самого срока в этом файле
    for fname, fsegs in by_file.items():
        w_refs = [s for s in fsegs if WARRANTY_REF.search(s.text)]
        if not w_refs:
            continue
        if not any(WARRANTY_NUM.search(s.text) for s in fsegs):
            out.append(Finding(
                finding_id='', type='missing_info', severity='review', source='rules',
                title=f'Срок гарантии не указан ({fname})',
                evidence=[_ev(w_refs[0])],
                calculation='В файле есть отсылка к гарантийному сроку, но конкретное число месяцев/лет не задано',
                recommendation='Указать конкретный гарантийный срок (в месяцах или годах) и момент начала его отсчёта'))

    out += glove_sizes(segments)
    return out


# Размеры перчаток: по ГОСТ Р 52239 крайние размеры открытые — код «6 и ниже» для XS и «9,0 и выше» для XL.
# Закрытый диапазон «XS (5,5-6)» или «XL (9-9,5)» вводит участников в заблуждение: так в решении ФАС по перчаткам
# (дело 1044, data/fas — пример Серёжи). Модель ловит это нестабильно, поэтому правило.
SIZE_RANGE = re.compile(r'\b([XХ]\s*[SL])\s*\(\s*(\d+(?:[.,]\d+)?)\s*[-–—]\s*(\d+(?:[.,]\d+)?)\s*\)')


def glove_sizes(segments: list[Segment]) -> list[Finding]:
    if not any(re.search(r'перчат', s.text, re.I) for s in segments):
        return []
    hits: dict[str, list[tuple[Segment, re.Match]]] = {}
    for s in segments:
        for m in SIZE_RANGE.finditer(s.text):
            size = re.sub(r'\s', '', m.group(1)).replace('Х', 'X').upper()
            hits.setdefault(size, []).append((s, m))
    code = {'XS': '6 и ниже', 'XL': '9,0 и выше'}
    bad = [(size, items) for size, items in hits.items() if size in code]
    if not bad:
        return []
    # одно замечание на весь размерный ряд: это одна проблема описания, как и в решении ФАС
    parts = [f'{size} {items[0][1].group(2)}–{items[0][1].group(3)} (по ГОСТ «{code[size]}»)' for size, items in bad]
    ev = [_ev(s, m.group(0)) for _, items in bad for s, m in items[:4]]
    n = sum(len(items) for _, items in bad)
    return [Finding(
        finding_id='', type='vague_requirement', severity='warning', source='rules',
        title='Размерный ряд не по ГОСТ Р 52239: ' + ', '.join(parts),
        evidence=ev[:8],
        calculation=('ГОСТ Р 52239 задаёт крайние размеры открытыми кодами: XS — «6 и ниже», XL — «9,0 и выше». '
                     f'Закрытый диапазон отсекает изделия по стандарту; ФАС признаёт такое описание нарушением. Мест: {n}'),
        recommendation='Указать крайние размеры кодами ГОСТ Р 52239: XS — «6 и ниже», XL — «9,0 и выше»')]
