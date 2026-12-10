import sys, json, time, re
from pathlib import Path
from dotenv import load_dotenv; load_dotenv('.env')
from reviser.pipeline import run
CHECKS = {
 1: lambda t: 'гарантийный срок' in t and ('24' in t or 'лет' in t) or ('24 месяц' in t and '5 лет' in t),
 2: lambda t: 'единицам срока' in t or ('календарн' in t and 'рабоч' in t),
 3: lambda t: 'замены некачественного' in t or 'срок замены' in t or '30 (тридцати)' in t,
 4: lambda t: 'третьих лиц' in t or ('монтаж' in t and ('исполнител' in t or 'силами' in t)),
 5: lambda t: 'шеф' in t,
 6: lambda t: 'поставщик' in t or 'договор' in t or 'спецификац' in t,
 7: lambda t: 'характеристик' in t and ('котл' in t or 'котельн' in t),
 8: lambda t: 'гарант' in t and ('не указан' in t or 'не установлен' in t or 'отсутств' in t) and ('здани' in t or 'фундамент' in t),
 9: lambda t: 'с –' in t or 'расшифр' in t or 'с+0,25' in t,
 10: lambda t: 'пуст' in t or 'пункт 11' in t or 'п. 11' in t,
 11: lambda t: '53-101-98' in t,
 12: lambda t: '3.13130.2026' in t or '131.13330.2025' in t,
 13: lambda t: 'сп 4.13130' in t and '2013' not in t,
 14: lambda t: 'пуэ' in t,
 15: lambda t: '261' in t,
 16: lambda t: '536' in t or 'паровых котлов' in t,
 17: lambda t: 'водный кодекс' in t,
 18: lambda t: 'утвержд' in t and 'вид' in t,
 19: lambda t: 'и др' in t or 'иным нормативным' in t or 'иных нормативных' in t or 'других регламентов' in t,
 20: lambda t: 'действующим стандартам' in t or 'действующих стандарт' in t,
 'cert': lambda t: 'сертификат' in t and ('2027' in t or 'срок действия' in t),
}
# Запуск: PYTHONPATH=. python scripts/score_case1.py "<папка Хеты>" <папка вывода> модель1,модель2
d = Path(sys.argv[1]); out = Path(sys.argv[2])
ps = sorted(p for p in d.iterdir() if p.suffix.lower() in {'.docx','.doc','.pdf'})
for m in sys.argv[3].split(','):
    live = {}; t0 = time.time()
    try:
        r = run(ps, out / m.replace('/', '_'), model=m, live=live, fixes=False)
    except Exception as e:
        print(json.dumps({'model': m, 'error': repr(e)[:200]}, ensure_ascii=False), flush=True); continue
    hit, noise = set(), []
    for f in r.findings:
        t = (f.title + ' ' + f.calculation + ' ' + ' '.join(e.quote for e in f.evidence)).lower()
        ks = [k for k, fn in CHECKS.items() if fn(t)]
        hit |= set(ks)
        if not ks: noise.append(f.title[:70])
    cost = sum((live.get(k) or {}).get('cost_rub') or 0 for k in ('llm', 'semantic', 'ocr'))
    print(json.dumps({'model': m, 'found': len([k for k in hit if k != 'cert']), 'items': sorted(k for k in hit if k != 'cert'),
                      'cert': 'cert' in hit, 'findings': len(r.findings), 'noise': noise, 'sec': round(time.time() - t0),
                      'cost': round(cost, 2), 'sem': (live.get('semantic') or {}).get('kept')}, ensure_ascii=False), flush=True)
