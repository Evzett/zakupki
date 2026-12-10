"""Чистка замечаний перед показом: без повторов, без «вариантов исполнения» и без пометок, которые не замечания.

1. «Не удалось сверить с нормой» — это не дефект ТЗ, а пробел нашего справочника: в отчёт не идёт.
2. Варианты исполнения: «стела высотой 7 000 мм (вариант 2)» и «9 000 мм (вариант 1)» — не противоречие.
   Числовое расхождение снимаем, если обе стороны стоят в одном фрагменте («высотой 7 000 и 9 000 мм»)
   или фрагмент прямо говорит о вариантах/исполнениях/типоразмерах.
3. Повторы: одинаковые замечания (тот же тип и параметр) склеиваем в одно — все места остаются в evidence.
4. Смысловое замечание, все места которого уже покрыты точным замечанием солвера, — дубль, убираем.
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
    for f in findings:
        if f.type == 'norm_value' and 'не удалось сверить' in f.title:
            dropped['not_checked'] += 1
        elif _is_variant(f, segs):
            dropped['variants'] += 1
            titles.append(f'вариант: {f.title[:80]}')
        else:
            kept.append(f)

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
            g.source == 'llm_judge' and g.type == f.type and ids & {e.segment_id for e in g.evidence}
            for g in final
        ):
            dropped['covered'] += 1
            titles.append(f'повтор: {f.title[:80]}')
            continue
        final.append(f)
    stats['cleanup'] = {**dropped, 'removed': titles[:20]}
    return final
