"""Сверка значений ТЗ с нормами ГОСТ/СП (ZAKUP-20): третья операция кейса куратора.

Для требования, рядом с которым в тексте стоит ссылка на НПА, берём норму из каталога
(``norm_values.json`` — распределённый из прогретого кэша НПА текст нормы: operator+value+unit) и
сравниваем ДЕТЕРМИНИРОВАННО тем же способом, что и солвер (units.to_canon + _satisfies). LLM здесь
не считает — он нужен лишь на этапе заполнения каталога из текста НПА (вне этого модуля).

Пример кейса: в ТЗ расчётная температура −50 °С, а по СП 131.13330 для посёлка −52 °С → значение ТЗ
не удовлетворяет норме. Норму для ссылки не нашли — «не удалось сверить», а не «ошибка». В замечании
цитата ТЗ, цитата НПА и ссылка на источник.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..contracts import Evidence, Finding, NormRef, Requirement, Segment
from .solver import _satisfies, _q, stems
from .units import fmt, to_canon

_DATA = Path(__file__).with_name('norm_values.json')


def _load_catalog() -> list[dict]:
    try:
        return json.loads(_DATA.read_text(encoding='utf-8')).get('entries', [])
    except Exception:  # noqa: BLE001
        return []


CATALOG = _load_catalog()
# Семейства НПА, для которых у нас в принципе есть нормы: по ним уместна пометка «не удалось сверить».
CHECKABLE = {e['code'] for e in CATALOG}


def _code_family(code: str) -> str:
    """«СП 131.13330.2020» и «СП 131.13330» -> общий ключ «СП 131.13330»."""
    return code.rsplit('.', 1)[0] if code.count('.') >= 2 else code


def _match_score(entry: dict, req: Requirement, seg: Segment) -> float:
    """Насколько норма относится к требованию: доля ключевых слов нормы, встреченных в требовании."""
    hay = stems(f'{req.object} {req.parameter} {req.quote} {seg.section}')
    kws = entry.get('keywords', [])
    if not kws:
        return 0.0
    hit = sum(any(st.startswith(kw[:5]) or kw.startswith(st[:5]) for st in hay) for kw in kws)
    loc = entry.get('location') or []
    if loc:
        text = f'{seg.text} {seg.section}'.lower().replace('ё', 'е')
        if not any(l in text for l in loc):
            return 0.0
    return hit / len(kws)


def _best(req: Requirement, seg: Segment, codes: set[str]) -> tuple[dict | None, float]:
    """Лучшая норма каталога для требования среди упомянутых рядом НПА (top-1 из top-3 по score)."""
    cand = [(e, _match_score(e, req, seg)) for e in CATALOG if _code_family(e['code']) in codes]
    cand = [(e, s) for e, s in cand if s > 0]
    cand.sort(key=lambda es: es[1], reverse=True)
    if not cand:
        return None, 0.0
    e, s = cand[0]
    return (e, s) if s >= 0.4 else (None, s)


def check_norm_values(reqs: list[Requirement], norms: list[NormRef], segments: list[Segment],
                      emb: dict | None = None) -> list[Finding]:
    segs = {s.segment_id: s for s in segments}
    # какие НПА (по семейству) упомянуты в каждом сегменте
    codes_in_seg: dict[str, set[str]] = {}
    for n in norms:
        for sid in n.mentions:
            codes_in_seg.setdefault(sid, set()).add(_code_family(n.code))

    out: list[Finding] = []
    seen: set[tuple] = set()
    for r in reqs:
        seg = segs.get(r.segment_id)
        codes = codes_in_seg.get(r.segment_id)
        if not seg or not codes:
            continue                                   # сверяем только требования со ссылкой на НПА рядом
        entry, _score = _best(r, seg, codes)
        tz_ev = Evidence(segment_id=r.segment_id, file=seg.file, section=seg.section, quote=r.quote)
        if entry is None:
            if codes & CHECKABLE:                      # НПА знаем, а нормы под требование нет — честно
                key = ('nv_skip', r.segment_id, r.quote)
                if key in seen:
                    continue
                seen.add(key)
                out.append(Finding(finding_id='', type='norm_value', severity='review',
                                   title=f'{r.parameter}: не удалось сверить с {", ".join(sorted(codes & CHECKABLE))}',
                                   evidence=[tz_ev], recommendation='Сверить значение с нормой вручную',
                                   source='norm_checker'))
            continue

        tz_canon, tz_q = to_canon(r.value, r.unit)
        nv_canon, nv_q = to_canon(float(entry['value']), entry['unit'])
        npa_ev = Evidence(segment_id=r.segment_id, file=entry['source'], section=entry.get('note', ''),
                          quote=entry['quote'])
        key = ('nv', r.segment_id, r.quote, entry['code'])
        if key in seen:
            continue
        seen.add(key)
        if tz_q.dim != nv_q.dim:                       # разные размерности — не сверяем молча
            continue
        op, val = entry['operator'], float(entry['value'])
        ok = _satisfies(tz_canon, op, nv_canon)
        opsym = {'>=': '≥ ', '<=': '≤ ', '>': '> ', '<': '< ', '=': '='}.get(op, '')
        need = f'{opsym}{fmt(val)} {entry["unit"]}'
        if ok:
            out.append(Finding(finding_id='', type='norm_value', severity='review',
                               title=f'{r.parameter}: соответствует {entry["code"]}',
                               evidence=[tz_ev, npa_ev],
                               calculation=f'{_q(r)} удовлетворяет норме {need}',
                               recommendation='', source='norm_checker'))
        else:
            out.append(Finding(finding_id='', type='norm_value', severity='error',
                               title=f'{r.parameter}: значение ТЗ не соответствует {entry["code"]}',
                               evidence=[tz_ev, npa_ev],
                               calculation=f'в ТЗ {_q(r)}, по {entry["code"]} требуется {need}',
                               recommendation=f'Привести значение к норме {entry["source"]}',
                               source='norm_checker'))
    return out
