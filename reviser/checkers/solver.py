"""Детерминированный солвер противоречий. Никакого LLM: каждое замечание — две цитаты и расчёт.

1. Группировка требований «об одном и том же»: одинаковая размерность + близкие object/parameter
   (эмбеддинги bge-m3 через тот же API, если доступны; иначе основы слов + словарь синонимов).
2. Проверки внутри группы:
   arithmetic         — N × значение на единицу против суммарного требования (3 × 0,1 МВт < 0,4 МВт);
   threshold_mismatch — разные пороги одного параметра (≥ 2,70 м и ≥ 2,75 м);
   value_mismatch     — разные точные значения (5,0 и 11,0 м³/сут) или значение вне порога;
   unit_mismatch      — один тип срока в календарных и в рабочих днях (20 кал. vs 14 раб.).
"""
from __future__ import annotations

import itertools
import math
import re
from collections import defaultdict

from ..contracts import Evidence, Finding, Requirement, Segment
from .units import fmt, to_canon

# Синонимы и сокращения, которые часто встречаются в ТЗ: regex по исходному тексту -> общий тег
ALIASES = [
    (r'\bлос\b|очистн\w* сооруж|биологич\w* очистк', 'очист'),
    (r'\bкнс\b|канализационн\w* насосн', 'кнс'),
    (r'котл|котел|котёл|котельн|\bбмк\b', 'котел'),
    (r'помещени', 'помещ'),
    (r'здани', 'здани'),
]
# Понятия, которые надо сравнивать даже при разных формулировках. Ключ — набор основ (первые 5 букв),
# которые должны встретиться в object + parameter + quote одновременно.
CONCEPTS = {
    'repair_time': [('ремон',), ('устра', 'недос'), ('восст', 'работ'), ('замен',)],
    'room_height': [('высот', 'помещ')],
    'service_life': [('срок', 'экспл'), ('срок', 'служб')],
}
STOP = {'и', 'в', 'на', 'по', 'с', 'для', 'не', 'от', 'до', 'из', 'к', 'о', 'при', 'течение'}


def stems(text: str) -> set[str]:
    t = text.lower().replace('ё', 'е')
    t = re.sub(r'[^a-zа-я0-9 ]+', ' ', t)
    words = [w for w in t.split() if w not in STOP and len(w) > 1]
    return {w[:6] if len(w) > 6 else w for w in words}


def norm_object(obj: str) -> set[str]:
    text = obj.lower().replace('ё', 'е')
    tags = {w[:5] for w in stems(obj)}
    for rx, tag in ALIASES:
        if re.search(rx, text):
            tags.add(tag)
    return tags


def overlap(a: set, b: set) -> float:
    return len(a & b) / max(1, min(len(a), len(b)))


def concept(r: Requirement) -> str | None:
    words = {w[:5] for w in re.findall(r'[а-я]+', f'{r.object} {r.parameter} {r.quote}'.lower().replace('ё', 'е'))}
    for name, variants in CONCEPTS.items():
        if any(all(k in words for k in v) for v in variants):
            return name
    return None


def jaccard(a: set, b: set) -> float:
    return len(a & b) / max(1, len(a | b))


def similar(a: Requirement, b: Requirement, emb: dict | None) -> str | None:
    """'strong' — один и тот же параметр; 'weak' — однотипные сроки с разной формулировкой; None — разные.

    Эмбеддинги только подтверждают близость (cos ≥ 0.93) при частичном совпадении слов параметра:
    без этого bge-m3 склеивает «вес снегового покрова» и «ветровое давление».
    """
    pa, pb = {x[:5] for x in stems(a.parameter)}, {x[:5] for x in stems(b.parameter)}
    oa, ob = norm_object(a.object), norm_object(b.object)
    obj_ok = overlap(oa, ob) >= 0.5 or not oa or not ob
    ca, cb = concept(a), concept(b)
    if ca == cb == 'room_height':
        return 'strong'
    if jaccard(pa, pb) >= 0.5 and obj_ok:
        return 'strong'
    if emb is not None and a.req_id in emb and b.req_id in emb and jaccard(pa, pb) >= 0.34 and obj_ok:
        va, vb = emb[a.req_id], emb[b.req_id]
        cos = sum(x * y for x, y in zip(va, vb)) / (math.sqrt(sum(x * x for x in va)) * math.sqrt(sum(y * y for y in vb)) + 1e-12)
        if cos >= 0.93:
            return 'strong'
    if ca == cb == 'repair_time':
        return 'weak'
    return None


def _ev(r: Requirement, segs: dict[str, Segment]) -> Evidence:
    s = segs.get(r.segment_id)
    return Evidence(segment_id=r.segment_id, file=s.file if s else '', section=s.section if s else '', quote=r.quote)


def _q(r: Requirement) -> str:
    op = {'>=': '≥ ', '<=': '≤ ', '>': '> ', '<': '< ', '=': '', 'range': ''}[r.operator]
    if r.operator == 'range':
        return f'{fmt(r.value)}…{fmt(r.value_max or r.value)} {r.unit}'
    return f'{op}{fmt(r.value)} {r.unit}'


def _satisfies(v: float, op: str, t: float, t_max: float | None = None, eps: float = 1e-9) -> bool:
    if op == '>=':
        return v >= t - eps
    if op == '<=':
        return v <= t + eps
    if op == '>':
        return v > t + eps
    if op == '<':
        return v < t - eps
    if op == 'range':
        return t - eps <= v <= (t_max if t_max is not None else t) + eps
    return abs(v - t) <= eps * max(1, abs(t))


def check(reqs: list[Requirement], segments: list[Segment], emb: dict | None = None) -> list[Finding]:
    segs = {s.segment_id: s for s in segments}
    findings: list[Finding] = []
    seen: set[tuple] = set()

    def add(kind, sev, title, a, b, calc, rec):
        key = (kind, *sorted([a.segment_id + a.quote, b.segment_id + b.quote]))
        if key in seen:
            return
        seen.add(key)
        findings.append(Finding(finding_id=f'F{len(findings) + 1}', type=kind, severity=sev, title=title,
                                evidence=[_ev(a, segs), _ev(b, segs)], calculation=calc, recommendation=rec,
                                source='solver'))

    canon = {}
    for r in reqs:
        v, q = to_canon(r.value, r.unit)
        vmax = to_canon(r.value_max, r.unit)[0] if r.value_max is not None else None
        canon[r.req_id] = (v, vmax, q)

    for a, b in itertools.combinations(reqs, 2):
        if a.segment_id == b.segment_id:
            continue                    # внутри одного предложения разные числа — это разные параметры
        sa, sb = segs.get(a.segment_id), segs.get(b.segment_id)
        if sa and sb and sa.file == sb.file and sa.section and sa.section == sb.section:
            continue                    # соседние строки одного раздела перечисляют разные параметры
        va, vamax, qa = canon[a.req_id]
        vb, vbmax, qb = canon[b.req_id]
        if qa.dim != qb.dim or qa.dim in ('other', 'count'):
            continue
        # --- арифметика: N × «на единицу» против «суммарно»
        for each, total in ((a, b), (b, a)):
            if each.aggregate == 'each' and each.multiplier > 1 and total.aggregate == 'total':
                ve = canon[each.req_id][0]
                vt, vtmax, _ = canon[total.req_id]
                if not similar_param_only(each, total):
                    continue
                s = ve * each.multiplier
                if not _satisfies(s, total.operator, vt, vtmax):
                    add('arithmetic', 'error', f'Суммарный {total.parameter} не сходится с составом',
                        each, total,
                        f'{each.multiplier} × {fmt(each.value)} {each.unit} = {fmt(s / canon[each.req_id][2].factor)} '
                        f'{each.unit}, требуется {_q(total)}',
                        'Привести количество/мощность единиц и суммарное требование к согласованным значениям во всех файлах')
        sim = similar(a, b, emb)
        if not sim:
            continue
        sev = 'error' if sim == 'strong' else 'review'
        # --- сроки: разные виды дней
        if qa.dim == 'duration' and {qa.kind, qb.kind} == {'calendar', 'working'}:
            add('unit_mismatch', 'warning', f'Разные единицы срока: {a.parameter} / {b.parameter}', a, b,
                f'{_q(a)} vs {_q(b)} (1 рабочий день ≈ 1,4 календарного: {fmt(vb * 1.4 if qb.kind == "working" else vb)} '
                f'vs {fmt(va * 1.4 if qa.kind == "working" else va)} кал. дн.)',
                'Установить единый вид дней (календарные или рабочие) для однотипных сроков')
            continue
        if a.aggregate != b.aggregate and (a.multiplier > 1 or b.multiplier > 1):
            continue                                            # «на единицу» vs «суммарно» — уже проверено выше
        ops = {a.operator, b.operator}
        if ops <= {'>=', '>'} or ops <= {'<=', '<'}:
            if not math.isclose(va, vb, rel_tol=1e-9):
                add('threshold_mismatch', sev, f'Разные пороги: {a.parameter}', a, b,
                    f'{_q(a)} vs {_q(b)}', 'Оставить одно значение порога во всех файлах пакета')
        elif ops == {'='}:
            if not math.isclose(va, vb, rel_tol=1e-9):
                add('value_mismatch', sev, f'Разные значения: {a.parameter}', a, b,
                    f'{_q(a)} vs {_q(b)}', 'Привести значение к единому во всех файлах пакета')
        else:
            exact, bound = (a, b) if a.operator == '=' else (b, a)
            if exact.operator == '=' and bound.operator != '=':
                ve, vb_, vbm = canon[exact.req_id][0], canon[bound.req_id][0], canon[bound.req_id][1]
                if not _satisfies(ve, bound.operator, vb_, vbm):
                    add('value_mismatch', sev, f'Значение не удовлетворяет требованию: {bound.parameter}',
                        exact, bound, f'{_q(exact)} не удовлетворяет {_q(bound)}',
                        'Согласовать значение с требованием')
    return findings


def similar_param_only(each: Requirement, total: Requirement) -> bool:
    pa = {x[:5] for x in stems(each.parameter)}
    pb = {x[:5] for x in stems(total.parameter)} - {'сумма', 'суммар', 'общая', 'общей', 'устан', 'устано'}
    oa, ob = norm_object(each.object), norm_object(total.object)
    return bool(pa & pb) and (bool(oa & ob) or not oa or not ob)
