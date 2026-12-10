import sys, json, time
from pathlib import Path
from dotenv import load_dotenv; load_dotenv('.env')
from reviser.pipeline import run
d = Path(sys.argv[1]); out = Path(sys.argv[2]); m = sys.argv[3]
ps = sorted(p for p in d.iterdir() if p.suffix.lower() in {'.docx','.doc','.pdf','.rtf'})
live = {}; t = time.time()
r = run(ps, out, model=m, live=live, fixes=False)
print('время', round(time.time()-t), 'с; ocr', live.get('ocr'))
for f in r.files: print('  файл', f.name, '|', f.status, '|', f.segments, '|', f.note[:90])
print('ФАС:', json.dumps(live.get('fas'), ensure_ascii=False, indent=1))
for f in r.findings:
    print(f'  {f.finding_id} [{f.type}|{f.severity}] {f.title[:110]}')
    for e in f.evidence[:2]: print(f'      · {e.file[:25]}: «{e.quote[:110]}»')
