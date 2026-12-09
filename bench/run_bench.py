"""Бенчмарк моделей RouterAI на извлечении требований + сквозная проверка 4 противоречий.

    python -m bench.run_bench --models anthropic/claude-haiku-5.5 openai/gpt-4.1-mini --repeats 2
    python -m bench.run_bench --rules          # нижняя планка: экстрактор на правилах

Метрики на модель:
  recall      — доля эталонных требований, найденных с верным значением и размерностью;
  op_acc      — доля найденных с верным оператором (≥, ≤, =, диапазон);
  mult_acc    — верные multiplier/aggregate (важно для «3 котла по 0,1 МВт»);
  precision   — доля извлечённых, которые есть в эталоне (optional-значения не штрафуются);
  contra      — сколько из 4 обязательных противоречий нашёл солвер на извлечённом (из 4);
  json_fail   — невалидный JSON / ошибки API; sec — время на весь набор; cost_rub — по прайсу /models.
Результат: bench/results.json и bench/results.md
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

from reviser.checkers.solver import check
from reviser.checkers.units import to_canon
from reviser.contracts import Loc, Segment

from .gold import CONTRADICTIONS, EXTRA_OK, GOLD

OUT = Path(__file__).parent


def segments():
    return [Segment(segment_id=g[0], file=g[1], section=g[2], loc=Loc(kind='para', para=i), text=g[3])
            for i, g in enumerate(GOLD)]


def score(reqs, segs):
    gold = {g[0]: g[4] for g in GOLD}
    optional = {g[0]: g[5] for g in GOLD}
    tp = op_ok = mult_ok = 0
    n_gold = sum(len(v) for v in gold.values())
    used = set()
    matched_pred = 0
    for r in reqs:
        v, q = to_canon(r.value, r.unit)
        hit = None
        for j, (gv, gdim, gop, gk, gagg) in enumerate(gold.get(r.segment_id, [])):
            if q.dim == gdim and abs(r.value - gv) < 1e-9 and (r.segment_id, j) not in used:
                hit = j
                break
        if hit is not None:
            used.add((r.segment_id, hit))
            tp += 1
            matched_pred += 1
            gv, gdim, gop, gk, gagg = gold[r.segment_id][hit]
            op_ok += r.operator == gop
            mult_ok += (r.multiplier == gk) and (r.aggregate == gagg or gk == 1 and gagg == 'each')
        elif any(abs(r.value - o) < 1e-9 for o in optional.get(r.segment_id, [])):
            matched_pred += 1
    findings = check(reqs, segs)
    found = 0
    for a, b, kind in CONTRADICTIONS:
        if any(f.type == kind and {e.segment_id for e in f.evidence} == {a, b} for f in findings):
            found += 1
    false_f = [f for f in findings
               if not any({e.segment_id for e in f.evidence} == {a, b} for a, b, _ in CONTRADICTIONS + EXTRA_OK)]
    return {'recall': tp / n_gold, 'op_acc': op_ok / max(1, tp), 'mult_acc': mult_ok / max(1, tp),
            'precision': matched_pred / max(1, len(reqs)), 'contra': found, 'false_findings': len(false_f),
            'n_pred': len(reqs)}


def prices():
    try:
        import httpx
        from reviser import config
        r = httpx.get(config.LLM_BASE_URL + '/models', headers={'Authorization': f'Bearer {config.LLM_API_KEY}'}, timeout=30)
        return {m['id']: m.get('pricing', {}) for m in r.json()['data']}
    except Exception:  # noqa: BLE001
        return {}


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('--models', nargs='*', default=[])
    ap.add_argument('--rules', action='store_true')
    ap.add_argument('--repeats', type=int, default=1)
    ap.add_argument('--batch', type=int, default=10)
    a = ap.parse_args(argv)
    segs = segments()
    rows = []
    if a.rules:
        from reviser.extract.rules import extract_rules
        t = time.perf_counter()
        reqs = extract_rules(segs)
        rows.append({'model': 'rules (без LLM)', **score(reqs, segs), 'sec': time.perf_counter() - t,
                     'json_fail': 0, 'cost_rub': 0.0, 'repeats': 1})
    if a.models:
        from reviser.extract.llm import extract_requirements, make_client
        client = make_client()
        price = prices()
        for m in a.models:
            runs = []
            for _ in range(a.repeats):
                t = time.perf_counter()
                reqs, st = extract_requirements(segs, model=m, batch_size=a.batch, concurrency=4, client=client)
                sc = score(reqs, segs)
                p = price.get(m, {})
                cost = st.cost or (st.prompt_tokens * float(p.get('prompt') or 0) + st.completion_tokens * float(p.get('completion') or 0))
                runs.append({**sc, 'sec': time.perf_counter() - t, 'json_fail': st.invalid_json + len(st.errors),
                             'cost_rub': cost, 'errors': st.errors[:2]})
            agg = {k: statistics.mean(r[k] for r in runs) for k in ('recall', 'op_acc', 'mult_acc', 'precision', 'contra',
                                                                   'false_findings', 'sec', 'json_fail', 'cost_rub', 'n_pred')}
            agg['contra_min'] = min(r['contra'] for r in runs)
            rows.append({'model': m, **agg, 'repeats': a.repeats, 'errors': runs[-1].get('errors', [])})
            print(f'{m:45s} recall {agg["recall"]:.2f} op {agg["op_acc"]:.2f} mult {agg["mult_acc"]:.2f} '
                  f'prec {agg["precision"]:.2f} contra {agg["contra"]:.1f}/4 (min {agg["contra_min"]}) '
                  f'false {agg["false_findings"]:.1f} {agg["sec"]:.1f}s {agg["cost_rub"]:.3f}₽ fail {agg["json_fail"]:.1f}',
                  flush=True)
    prev = json.loads((OUT / 'results.json').read_text(encoding='utf-8')) if (OUT / 'results.json').exists() else []
    merged = {r['model']: r for r in prev}
    merged.update({r['model']: r for r in rows})
    allrows = sorted(merged.values(), key=lambda r: (-r['contra'], -r['recall'], r.get('cost_rub', 0)))
    (OUT / 'results.json').write_text(json.dumps(allrows, ensure_ascii=False, indent=2), encoding='utf-8')
    head = '| Модель | Противоречия из 4 (мин.) | Recall | Оператор | Кол-во/сумма | Precision | Ложные замечания | Время, с | Цена набора, ₽ | Сбои JSON/API |'
    lines = [head, '|' + '---|' * 10]
    for r in allrows:
        lines.append(f'| {r["model"]} | {r["contra"]:.1f} ({r.get("contra_min", r["contra"]):.0f}) | {r["recall"]:.2f} | '
                     f'{r["op_acc"]:.2f} | {r["mult_acc"]:.2f} | {r["precision"]:.2f} | {r["false_findings"]:.1f} | '
                     f'{r["sec"]:.1f} | {r["cost_rub"]:.3f} | {r["json_fail"]:.1f} |')
    (OUT / 'results.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines))


if __name__ == '__main__':
    main()
