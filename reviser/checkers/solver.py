"""Детерминированный солвер противоречий. Никакого LLM: каждое замечание — две цитаты и расчёт.

1. Нормализация единиц: свой словарь + pint (units.py) — всё в канонических единицах размерности.
2. Группировка требований «об одном и том же»: ключ (объект, параметр) после нормализации
   (основы слов + словарь синонимов + понятия), затем близость формулировок по bge-m3
   (эмбеддинги через тот же API, если доступны). Связи образуют группы параметров.
3. Проверки по каждой связи внутри группы — через пересечение интервалов допустимых значений:
   arithmetic         — N × значение на единицу против суммарного требования (3 × 0,1 МВт < 0,4 МВт);
   threshold_mismatch — разные пороги одного параметра (≥ 2,70 м и ≥ 2,75 м), взаимоисключающие
                        границы (≥ 150 мм и ≤ 114 мм), непересекающиеся или разные диапазоны;
   value_mismatch     — разные точные значения (5,0 и 11,0 м³/сут), значение вне порога,
                        перепутанные границы диапазона в одном требовании (от 150 до 114 мм);
   unit_mismatch      — разночтение по единицам срока: календарные vs рабочие дни (20 кал. vs 14 раб.).
"""
from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass, field

from ..contracts import Evidence, Finding, Requirement, Segment
from .units import fmt, parse_unit, to_canon

# Порог косинусной близости bge-m3 «объект | параметр». Эмбеддинги только подтверждают близость
# при частичном совпадении слов параметра: без этого bge-m3 склеивает «вес снегового покрова»
# и «ветровое давление» уже на 0,85+.
EMB_COS = 0.93
# Во сколько раз рабочий день длиннее календарного в пересчёте (5 рабочих = 7 календарных)
WORKING_TO_CALENDAR = 1.4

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
# Слова «суммарности», которые не меняют сам параметр: «суммарная тепловая мощность» ~ «тепловая мощность»
TOTAL_WORDS = {'сумма', 'суммар', 'общая', 'общей', 'устан', 'устано'}
# Слова-уточнения, которые не делают параметр другим: «номинальная мощность» ~ «мощность»
NEUTRAL = {'номин', 'расче', 'требу', 'значе', 'велич', 'показ', 'должн', 'менее', 'более'}
# Основы слов для срока ремонта/устранения недостатков (чтобы не путать со сроком самой гарантии)
REPAIR_WORDS = {'ремон', 'устра', 'восст', 'замен'}


def _is_warranty_period(p: set[str]) -> bool:
    return 'гаран' in p and not (p & REPAIR_WORDS)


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


def norm_param(par: str) -> set[str]:
    return {x[:5] for x in stems(par)}


def overlap(a: set, b: set) -> float:
    return len(a & b) / max(1, min(len(a), len(b)))


def jaccard(a: set, b: set) -> float:
    return len(a & b) / max(1, len(a | b))


def concept(r: Requirement) -> str | None:
    words = {w[:5] for w in re.findall(r'[а-я]+', f'{r.object} {r.parameter} {r.quote}'.lower().replace('ё', 'е'))}
    for name, variants in CONCEPTS.items():
        if any(all(k in words for k in v) for v in variants):
            return name
    return None


def _own_words(p: set[str], q: set[str], other_obj: set[str]) -> set[str]:
    """Слова параметра p, которых нет у параметра q и которые не объясняются объектом («мощность котла»)."""
    rest = p - q - other_obj - NEUTRAL
    return {w for w in rest if not any(re.search(rx, w) for rx, _ in ALIASES)}


def distinct_params(pa: set[str], pb: set[str], oa: set[str], ob: set[str]) -> bool:
    """У каждого параметра есть своё уточнение: «толщина утеплителя стен» vs «… кровли»,
    «температура холодной пятидневки» vs «… холодных суток» — это разные параметры."""
    return bool(_own_words(pa, pb, ob)) and bool(_own_words(pb, pa, oa))


def norm_key(r: Requirement) -> tuple:
    """Ключ (размерность, объект, параметр) после нормализации — первая ступень группировки."""
    return (parse_unit(r.unit).dim, frozenset(norm_object(r.object)), concept(r) or frozenset(norm_param(r.parameter)))


def _cos(va, vb) -> float:
    return sum(x * y for x, y in zip(va, vb)) / (math.sqrt(sum(x * x for x in va)) * math.sqrt(sum(y * y for y in vb)) + 1e-12)


def similar(a: Requirement, b: Requirement, emb: dict | None) -> str | None:
    """'strong' — один и тот же параметр; 'weak' — однотипные сроки с разной формулировкой; None — разные."""
    pa, pb = norm_param(a.parameter), norm_param(b.parameter)
    oa, ob = norm_object(a.object), norm_object(b.object)
    obj_ok = overlap(oa, ob) >= 0.5 or not oa or not ob
    ca, cb = concept(a), concept(b)
    if ca == cb == 'room_height':
        return 'strong'
    if pa and pa == pb and oa == ob:
        return 'strong'                                     # тот же ключ после нормализации
    if _is_warranty_period(pa) and _is_warranty_period(pb):
        return 'strong'     # гарантийный срок в одном контракте: разный — ошибка, даже для разного оборудования (куратор АГЗ, 09.12)
    if jaccard(pa, pb) >= 0.5 and obj_ok and not distinct_params(pa, pb, oa, ob):
        return 'strong'
    if emb is not None and a.req_id in emb and b.req_id in emb and jaccard(pa, pb) >= 0.34 and obj_ok:
        if _cos(emb[a.req_id], emb[b.req_id]) >= EMB_COS:
            return 'strong'
    if ca == cb == 'repair_time':
        return 'weak'
    return None


def similar_param_only(each: Requirement, total: Requirement) -> bool:
    """Для арифметики: параметр «на единицу» совпадает с суммарным без слов «суммарная/общая»."""
    pa = norm_param(each.parameter)
    pb = {x[:5] for x in stems(total.parameter)} - TOTAL_WORDS
    oa, ob = norm_object(each.object), norm_object(total.object)
    return bool(pa & pb) and (bool(oa & ob) or not oa or not ob)


# ---------- группировка ----------

@dataclass
class Group:
    """Группа требований об одном параметре: связи — пары, которые солвер сравнивает между собой."""
    key: str
    dim: str
    reqs: list[Requirement] = field(default_factory=list)
    links: list[tuple[Requirement, Requirement, str]] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {'key': self.key, 'dim': self.dim, 'req_ids': [r.req_id for r in self.reqs],
                'links': [(a.req_id, b.req_id, s) for a, b, s in self.links]}


def _comparable(a: Requirement, b: Requirement, segs: dict[str, Segment], canon: dict) -> bool:
    if a.segment_id == b.segment_id:
        return False                # внутри одного предложения разные числа — это разные параметры
    sa, sb = segs.get(a.segment_id), segs.get(b.segment_id)
    if sa and sb and sa.file == sb.file and sa.section and sa.section == sb.section:
        pa, pb = norm_param(a.parameter), norm_param(b.parameter)
        same_warranty = (_is_warranty_period(pa) and _is_warranty_period(pb)) or (
            bool(pa & REPAIR_WORDS) and bool(pb & REPAIR_WORDS)
        )
        if not same_warranty:
            return False            # соседние строки одного раздела перечисляют разные параметры
    qa, qb = canon[a.req_id][2], canon[b.req_id][2]
    return qa.dim == qb.dim and qa.dim not in ('other', 'count')


def _canon(reqs: list[Requirement]) -> dict:
    out = {}
    for r in reqs:
        v, q = to_canon(r.value, r.unit)
        vmax = to_canon(r.value_max, r.unit)[0] if r.value_max is not None else None
        out[r.req_id] = (v, vmax, q)
    return out


def _groups(reqs: list[Requirement], segs: dict[str, Segment], canon: dict, emb: dict | None) -> list[Group]:
    parent = {r.req_id: r.req_id for r in reqs}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    links = []
    for a, b in itertools.combinations(reqs, 2):
        if not _comparable(a, b, segs, canon):
            continue
        s = similar(a, b, emb)
        if s:
            links.append((a, b, s))
            parent[find(a.req_id)] = find(b.req_id)
    by_root: dict[str, Group] = {}
    for r in reqs:
        root = find(r.req_id)
        if root not in by_root:
            by_root[root] = Group(key=f'{r.object} · {r.parameter}', dim=canon[r.req_id][2].dim)
        by_root[root].reqs.append(r)
    for a, b, s in links:
        by_root[find(a.req_id)].links.append((a, b, s))
    return list(by_root.values())


def group_requirements(reqs: list[Requirement], segments: list[Segment], emb: dict | None = None) -> list[Group]:
    """Группы параметров (только те, где есть что сравнивать: ≥ 2 требований)."""
    segs = {s.segment_id: s for s in segments}
    return [g for g in _groups(reqs, segs, _canon(reqs), emb) if len(g.reqs) > 1]


# ---------- интервалы ----------

INF = math.inf


def interval(op: str, v: float, vmax: float | None) -> tuple[float, bool, float, bool]:
    """Множество допустимых значений: (низ, низ включён, верх, верх включён)."""
    if op == '>=':
        return v, True, INF, False
    if op == '>':
        return v, False, INF, False
    if op == '<=':
        return -INF, False, v, True
    if op == '<':
        return -INF, False, v, False
    if op == 'range':
        hi = vmax if vmax is not None else v
        return min(v, hi), True, max(v, hi), True
    return v, True, v, True


def _close(x: float, y: float) -> bool:
    return math.isclose(x, y, rel_tol=1e-9, abs_tol=1e-12)


def intersects(i1: tuple, i2: tuple) -> bool:
    lo, lo_in = max((i1[0], i1[1]), (i2[0], i2[1]), key=lambda t: (t[0], not t[1]))
    hi, hi_in = min((i1[2], i1[3]), (i2[2], i2[3]), key=lambda t: (t[0], t[1]))
    if _close(lo, hi):
        return lo_in and hi_in
    return lo < hi


def _satisfies(v: float, op: str, t: float, t_max: float | None = None) -> bool:
    return intersects((v, True, v, True), interval(op, t, t_max))


# ---------- текст замечаний ----------

def _ev(r: Requirement, segs: dict[str, Segment]) -> Evidence:
    s = segs.get(r.segment_id)
    return Evidence(segment_id=r.segment_id, file=s.file if s else '', section=s.section if s else '', quote=r.quote)


def _q(r: Requirement) -> str:
    op = {'>=': '≥ ', '<=': '≤ ', '>': '> ', '<': '< ', '=': '', 'range': ''}[r.operator]
    if r.operator == 'range':
        return f'{fmt(r.value)}…{fmt(r.value_max if r.value_max is not None else r.value)} {r.unit}'
    return f'{op}{fmt(r.value)} {r.unit}'


def _qc(r: Requirement, other: Requirement, canon: dict) -> str:
    """Как _q, но с пересчётом в каноническую единицу, если у пары разные единицы (2750 мм = 2,75 м)."""
    v, vmax, q = canon[r.req_id]
    q2 = canon[other.req_id][2]
    if q.pint == q2.pint or q.dim in ('duration', 'temperature') or math.isclose(q.factor, 1.0):
        return _q(r)
    c = f'{fmt(v)}…{fmt(vmax)}' if r.operator == 'range' and vmax is not None else fmt(v)
    return f'{_q(r)} (= {c} {q.canon})'


def _pair_text(a: Requirement, b: Requirement, canon: dict, sep: str = ' vs ') -> str:
    return f'{_qc(a, b, canon)}{sep}{_qc(b, a, canon)}'


# ---------- проверки ----------

def check(reqs: list[Requirement], segments: list[Segment], emb: dict | None = None,
          stats: dict | None = None) -> list[Finding]:
    """Все замечания солвера. stats (если передан) получает число групп параметров и связей в них."""
    segs = {s.segment_id: s for s in segments}
    canon = _canon(reqs)
    findings: list[Finding] = []
    seen: set[tuple] = set()

    def add(kind, sev, title, rs, calc, rec):
        key = (kind, *sorted(r.segment_id + r.quote for r in rs))
        if key in seen:
            return
        seen.add(key)
        findings.append(Finding(finding_id=f'F{len(findings) + 1}', type=kind, severity=sev, title=title,
                                evidence=[_ev(r, segs) for r in rs], calculation=calc, recommendation=rec,
                                source='solver'))

    # --- одно требование: перепутанные границы диапазона («от 150 до 114 мм»)
    for r in reqs:
        v, vmax, _ = canon[r.req_id]
        if r.operator == 'range' and vmax is not None and v > vmax and not _close(v, vmax):
            add('value_mismatch', 'error', f'Некорректный диапазон: минимум больше максимума ({r.parameter})', [r],
                f'от {fmt(r.value)} до {fmt(r.value_max)} {r.unit}: {fmt(r.value)} > {fmt(r.value_max)}',
                'Исправить границы диапазона: нижняя должна быть не больше верхней (ч. 2 ст. 33 44-ФЗ)')

    # --- арифметика: N × «на единицу» против «суммарно» (сравниваются и разные по формулировке параметры)
    for a, b in itertools.combinations(reqs, 2):
        if not _comparable(a, b, segs, canon):
            continue
        for each, total in ((a, b), (b, a)):
            if not (each.aggregate == 'each' and each.multiplier > 1 and total.aggregate == 'total'):
                continue
            if not similar_param_only(each, total):
                continue
            ve, _, qe = canon[each.req_id]
            vt, vtmax, _ = canon[total.req_id]
            s = ve * each.multiplier
            if not _satisfies(s, total.operator, vt, vtmax):
                add('arithmetic', 'error', f'Не сходится с составом: {total.parameter}', [each, total],
                    f'{each.multiplier} × {fmt(each.value)} {each.unit} = {fmt(s / qe.factor)} {each.unit}, '
                    f'требуется {_qc(total, each, canon)}',
                    'Привести количество/мощность единиц и суммарное требование к согласованным значениям во всех файлах')

    # --- связи внутри групп параметров
    groups = _groups(reqs, segs, canon, emb)
    for g in groups:
        for a, b, sim in g.links:
            _compare(a, b, sim, canon, add)
    if stats is not None:
        stats['parameter_groups'] = sum(len(g.reqs) > 1 for g in groups)
        stats['parameter_links'] = sum(len(g.links) for g in groups)
    return findings


def _compare(a: Requirement, b: Requirement, sim: str, canon: dict, add) -> None:
    va, vamax, qa = canon[a.req_id]
    vb, vbmax, qb = canon[b.req_id]
    sev = 'error' if sim == 'strong' else 'review'

    # --- сроки: один параметр в разных видах дней — отдельное замечание
    if qa.dim == 'duration' and {qa.kind, qb.kind} == {'calendar', 'working'}:
        cal = lambda v, q: v * WORKING_TO_CALENDAR if q.kind == 'working' else v  # noqa: E731
        # куратор АГЗ (09.12): расходящиеся однотипные сроки — ошибка, а не предупреждение
        add('unit_mismatch', 'error', f'Разночтение по единицам срока: {a.parameter} / {b.parameter}', [a, b],
            f'{_q(a)} vs {_q(b)} (1 рабочий день ≈ {fmt(WORKING_TO_CALENDAR)} календарного: '
            f'{fmt(cal(va, qa))} vs {fmt(cal(vb, qb))} кал. дн.)',
            'Установить единый вид дней (календарные или рабочие) для однотипных сроков')
        return
    if a.aggregate != b.aggregate and (a.multiplier > 1 or b.multiplier > 1):
        return                                              # «на единицу» vs «суммарно» — это арифметика

    ia, ib = interval(a.operator, va, vamax), interval(b.operator, vb, vbmax)
    lower, upper = {'>=', '>'}, {'<=', '<'}
    ops = {a.operator, b.operator}

    if ops <= lower or ops <= upper:                        # однонаправленные пороги
        if not _close(va, vb):
            add('threshold_mismatch', sev, f'Разные пороги: {a.parameter}', [a, b], _pair_text(a, b, canon),
                'Оставить одно значение порога во всех файлах пакета')
        elif a.operator != b.operator:                      # «не менее 24» и «более 24»
            add('threshold_mismatch', sev, f'Разная формулировка: {a.parameter}', [a, b],
                _pair_text(a, b, canon) + ': в одном месте граница включена, в другом нет',
                'Сформулировать границу одинаково во всех файлах: «не менее» или «более»')
        return
    if ops == {'='}:
        if not _close(va, vb):
            add('value_mismatch', sev, f'Разные значения: {a.parameter}', [a, b], _pair_text(a, b, canon),
                'Привести значение к единому во всех файлах пакета')
        return
    if '=' in ops:                                          # точное значение против порога/диапазона
        exact, bound = (a, b) if a.operator == '=' else (b, a)
        if not intersects(ia, ib):
            add('value_mismatch', sev, f'Значение не удовлетворяет требованию: {bound.parameter}', [exact, bound],
                _pair_text(exact, bound, canon, ' не удовлетворяет '), 'Согласовать значение с требованием')
        elif bound.operator != 'range' and (_close(va, vb) or (sim == 'strong' and qa.dim == 'duration')):
            # «24 месяца» и «не менее 24 / 12 месяцев»: куратор АГЗ (09.12) — это ошибка, такие находят постоянно.
            # Разные числа — только для сроков: «высота 2,8 м» при «не менее 2,7 м» — значение в норме, не ошибка
            add('threshold_mismatch', sev, f'Разная формулировка: {bound.parameter}', [exact, bound],
                _pair_text(exact, bound, canon) + ': в одном месте точное значение, в другом — граница',
                'Сформулировать требование одинаково во всех файлах: либо точное значение, либо «не менее / не более»')
        return
    if sim != 'strong':
        return                  # «гарантия ≥ 5 лет» и «ремонт ≤ 20 дней» связаны лишь понятием — границы не сравниваем
    if not intersects(ia, ib):                              # ≥ A и ≤ B при A > B; непересекающиеся диапазоны
        add('threshold_mismatch', sev, f'Взаимоисключающие границы: {a.parameter}', [a, b],
            _pair_text(a, b, canon, ' несовместимо с ') + ': ни одно значение не удовлетворяет обоим требованиям',
            'Согласовать границы: допустимый интервал значений не должен быть пустым (ч. 2 ст. 33 44-ФЗ)')
        return
    if a.operator == b.operator == 'range' and not (_close(ia[0], ib[0]) and _close(ia[2], ib[2])):
        add('threshold_mismatch', sev, f'Разные диапазоны: {a.parameter}', [a, b], _pair_text(a, b, canon),
            'Оставить один диапазон во всех файлах пакета')
        return
    if 'range' in ops and ops & (lower | upper):
        rng, bnd = (a, b) if a.operator == 'range' else (b, a)
        ir, ibnd = (ia, ib) if a.operator == 'range' else (ib, ia)
        # Если весь диапазон лежит внутри порога (например 20..30 при >= 15) — конфликта нет;
        # если часть диапазона нарушает порог (20..30 при <= 25) — разночтение границ.
        lo_ok = (ir[0] > ibnd[0] or (_close(ir[0], ibnd[0]) and (ibnd[1] or not ir[1])))
        hi_ok = (ir[2] < ibnd[2] or (_close(ir[2], ibnd[2]) and (ibnd[3] or not ir[3])))
        if not (lo_ok and hi_ok):
            add('threshold_mismatch', sev, f'Диапазон выходит за порог: {rng.parameter}', [rng, bnd],
                _pair_text(rng, bnd, canon),
                'Согласовать границы диапазона с пороговым требованием во всех файлах пакета')
