"""Чистка замечаний перед показом: без повторов, без «вариантов исполнения» и без пометок, которые не замечания.

1. «Не удалось сверить с нормой» — это не дефект ТЗ, а пробел нашего справочника: в отчёт не идёт.
2. Варианты исполнения: «стела высотой 7 000 мм (вариант 2)» и «9 000 мм (вариант 1)» — не противоречие.
   Числовое расхождение снимаем, если обе стороны стоят в одном фрагменте («высотой 7 000 и 9 000 мм»)
   или фрагмент прямо говорит о вариантах/исполнениях/типоразмерах.
3. Повторы: одинаковые замечания (тот же тип и параметр) склеиваем в одно — все места остаются в evidence.
4. Смысловое замечание, все места которого уже покрыты точным замечанием солвера, — дубль, убираем.
5. Разные позиции одной таблицы («перчатки смотровые» и «перчатки хирургические») — не противоречие.
6. Смысловые замечания-шум: «противоречие» между одинаковыми цитатами, цитаты из одних номеров строк,
   «нет приложения» в проекте контракта, повтор того же требования из другого файла.
"""
from __future__ import annotations

import re

from ..contracts import Finding, Segment

NUMERIC = ('value_mismatch', 'threshold_mismatch', 'unit_mismatch')
VARIANT = re.compile(r'вариант|исполнени[еяю]\s*(?:№\s*)?\d|типоразмер|модел[ьи]\s*\d|тип\s*\d|опци|'
                     r'размер\w*\s+(?:[XХ]{0,3}[SМMLХ]|\d)', re.I)   # «вес перчатки размером XS / S / M» — разные изделия
NUM = re.compile(r'(?<![\w³²])\d{1,3}(?:[ \u00a0]\d{3})*(?:[.,]\d+)?(?![\d\w])|(?<![\w³²])\d+(?:[.,]\d+)?(?![\d\w])')
MAX_EVIDENCE = 8


def _nums(s: str) -> set[str]:
    out = set()
    for m in NUM.findall(s or ''):
        try:
            out.add(f"{float(re.sub(r'\s', '', m).replace(',', '.')):g}")
        except ValueError:
            pass
    return out


def _is_variant(f: Finding, segs: dict[str, Segment]) -> bool:
    if f.type not in NUMERIC:
        return False
    texts = [(segs[e.segment_id].text if e.segment_id in segs else e.quote) for e in f.evidence]
    if any(VARIANT.search(t) for t in texts):
        return True
    sides = f.calculation.split('(')[0].split(' vs ')
    if f.type == 'arithmetic' or len(sides) != 2:
        return False
    a, b = (sorted(_nums(s))[:1] for s in sides)              # первое число каждой стороны — сравниваемые значения
    if not a or not b or a == b:
        return False
    vals = set(a) | set(b)
    return any(vals <= _nums(t) for t in texts)                 # обе стороны в одном фрагменте: «7 000 и 9 000 мм»


def _positions(f: Finding, segs: dict[str, Segment]) -> bool:
    """Числовое расхождение внутри одной таблицы одного файла между строками разных позиций (разделов)."""
    if f.type not in NUMERIC or len(f.evidence) < 2:
        return False
    tables, secs = set(), set()
    for e in f.evidence:
        m = re.match(r'(.+)#(t\d+)r\d+', e.segment_id)
        s = segs.get(e.segment_id)
        if not m or not s or not (s.section or '').strip():
            return False
        tables.add((m.group(1), m.group(2)))
        secs.add(s.section.strip().lower())
    return len(tables) == 1 and len(secs) >= 2


GISP = re.compile(r'системой ГИСП|реестре российской промышленной продукции', re.I)


def _gisp_pair(f: Finding, gisp: set[str]) -> bool:
    """Уведомления ГИСП — по одному на позицию закупки: разные значения в двух уведомлениях — разные товары."""
    if f.type not in NUMERIC + ('text_conflict',):
        return False
    files = {e.file for e in f.evidence}
    return len(files) >= 2 and files <= gisp


def _norm(q: str) -> str:
    q = re.sub(r'^\s*\d{1,3}\s+(?=\D)', '', q or '')          # номер строки таблицы ГИСП в начале
    return re.sub(r'[^0-9a-zа-яё<>=]', '', q.lower().replace('ё', 'е').replace(',', '.'))


def _same_quotes(f: Finding) -> bool:
    """«Противоречие» модели, где две главные цитаты говорят одно и то же (230–260 и 230–260)."""
    if f.source != 'llm_judge' or f.type != 'text_conflict' or len(f.evidence) < 2:
        return False
    a, b = (re.sub(r'^\s*\d{1,3}\s+(?=\D)', '', e.quote or '') for e in f.evidence[:2])
    if _nums(a) != _nums(b):
        return False
    wa, wb = (set(re.findall(r'[а-яёa-z]{3,}', x.lower().replace('ё', 'е'))) for x in (a, b))
    if not wa or not wb:                      # «длина мм >= 230 и <= 260» и «>= 230 и <= 260» — те же числа
        return bool(_nums(a)) or _norm(a) == _norm(b)
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.8    # «отделка: текстурный рисунок…» и «текстурный рисунок…»


CONTRACT_ANNEX = re.compile(r'приложени|спецификац|техническ\w* задани', re.I)


def _contract_annex(f: Finding) -> bool:
    """«Нет приложения / спецификации / ТЗ» по проекту контракта: в проекте это заготовка, ТЗ лежит отдельным файлом."""
    return (f.source == 'llm_judge' and f.type == 'missing_info' and bool(CONTRACT_ANNEX.search(f.title))
            and bool(re.match(r'(отсутству|нет\b|не приложен|пуст)', f.title.strip(), re.I))
            and all(re.search(r'контракт|договор', e.file, re.I) for e in f.evidence))


def _strip_row_numbers(f: Finding) -> Finding | None:
    """Цитаты из одних номеров строк («10», «11») — не текст ТЗ; без других цитат замечания нет."""
    if f.source != 'llm_judge':
        return f
    ev = [e for e in f.evidence if re.search(r'[A-Za-zА-Яа-яЁё]', e.quote or '') or len((e.quote or '').strip()) > 4]
    if not ev:
        return None
    if len(ev) < len(f.evidence):
        f = f.model_copy(update={'evidence': ev})
    return f


def _quotes_overlap(f: Finding, g: Finding) -> bool:
    """Главные цитаты (первые) про одно требование; общие фразы бланка вроде «значение не может изменяться» не в счёт."""
    if not f.evidence or not g.evidence:
        return False
    x, y = _norm(f.evidence[0].quote), _norm(g.evidence[0].quote)
    return len(x) >= 15 and len(y) >= 15 and (x in y or y in x)


def _key(f: Finding) -> tuple:
    if f.type in ('norm_status', 'norm_format', 'broken_xref', 'missing_info'):
        key_text = f.title
    else:
        key_text = f.title.split(':', 1)[1] if ':' in f.title else f.title
    return f.type, re.sub(r'\s+', ' ', key_text.lower()).strip()


def _title_words(title: str) -> set[str]:
    return {w[:5] for w in re.findall(r'[а-яёa-z0-9]{4,}', title.lower().replace('ё', 'е'))}


def clean_findings(findings: list[Finding], segments: list[Segment], stats: dict | None = None) -> list[Finding]:
    stats = stats if stats is not None else {}
    segs = {s.segment_id: s for s in segments}
    dropped = {'not_checked': 0, 'variants': 0, 'merged': 0, 'covered': 0}
    titles: list[str] = []
    kept: list[Finding] = []
    dropped['noise'] = 0
    gisp = {s.file for s in segments if GISP.search(s.text or '')}
    for f in findings:
        f2 = _strip_row_numbers(f)
        if f.type == 'norm_value' and 'не удалось сверить' in f.title:
            dropped['not_checked'] += 1
        elif _is_variant(f, segs) or _positions(f, segs) or _gisp_pair(f, gisp):
            dropped['variants'] += 1
            titles.append(f'вариант: {f.title[:80]}')
        elif f2 is None or _same_quotes(f) or _contract_annex(f):
            dropped['noise'] += 1
            titles.append(f'шум: {f.title[:80]}')
        else:
            kept.append(f2)

    merged: dict[tuple, Finding] = {}
    order: list[tuple] = []
    for f in kept:
        k = _key(f) if f.source != 'llm_judge' else ('llm', id(f))
        if k not in merged:
            merged[k] = f.model_copy(deep=True)
            order.append(k)
            continue
        dropped['merged'] += 1
        base = merged[k]
        have = {(e.segment_id, e.quote) for e in base.evidence}
        for e in f.evidence:
            if (e.segment_id, e.quote) not in have and len(base.evidence) < MAX_EVIDENCE:
                base.evidence.append(e)
                have.add((e.segment_id, e.quote))
        if f.calculation and f.calculation not in base.calculation and len(base.calculation) < 300:
            base.calculation = f'{base.calculation}; {f.calculation}' if base.calculation else f.calculation
        if f.severity == 'error':
            base.severity = 'error'
    result = [merged[k] for k in order]

    exact = [set(e.segment_id for e in f.evidence) for f in result if f.source != 'llm_judge']
    exact_typed = [(f.type, set(e.segment_id for e in f.evidence), _title_words(f.title))
                   for f in result if f.source != 'llm_judge']
    final = []
    for f in result:
        ids = {e.segment_id for e in f.evidence}
        fw = _title_words(f.title) if f.source == 'llm_judge' else set()
        annex = re.search(r'приложени\w*\s*№?\s*(\d+)', f.title, re.I)
        if f.source == 'llm_judge' and f.type == 'missing_info' and annex and any(
            g.type == 'broken_xref' and re.search(rf'приложени\w*\s*№?\s*{annex.group(1)}\b', g.title, re.I) for g in result
        ):
            dropped['covered'] += 1                    # «нет приложения № 1» уже сказано правилом ссылок
            titles.append(f'дубль: {f.title[:80]}')
            continue
        if f.source == 'llm_judge' and (
            any(ids <= other for other in exact)
            or any(t == f.type and ids & other and (t != 'missing_info' or (fw & tw))
                   for t, other, tw in exact_typed)
        ):
            dropped['covered'] += 1
            titles.append(f'дубль: {f.title[:80]}')
            continue
        # два одинаковых замечания модели («Не указан гарантийный срок на товар» дважды) — оставляем одно
        # (то же место в документе тем же типом; одинаковый заголовок про разные места — разные замечания)
        if f.source == 'llm_judge' and any(
            g.source == 'llm_judge' and g.type == f.type
            and (ids & {e.segment_id for e in g.evidence} or _quotes_overlap(f, g))
            for g in final
        ):
            dropped['covered'] += 1
            titles.append(f'повтор: {f.title[:80]}')
            continue
        final.append(f)
    stats['cleanup'] = {**dropped, 'removed': titles[:20]}
    return final
