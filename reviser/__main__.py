"""CLI.

    python -m reviser run "путь/к/пакету" --out out/case1 [--model anthropic/claude-haiku-5.5] [--no-llm] [--offline]
    python -m reviser segments "путь/к/пакету"            # только разбор, для отладки
    python -m reviser serve                                # FastAPI на :8000
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SUPPORTED = ('.docx', '.doc', '.pdf')


def collect(paths: list[str]) -> list[Path]:
    out = []
    for p in map(Path, paths):
        out += sorted(x for x in p.iterdir() if x.suffix.lower() in SUPPORTED) if p.is_dir() else [p]
    return out


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run')
    r.add_argument('paths', nargs='+')
    r.add_argument('--out', default='out/run')
    r.add_argument('--model', default=None)
    r.add_argument('--no-llm', action='store_true', help='экстрактор на правилах, без API')
    r.add_argument('--offline', action='store_true', help='не ходить в standartgost.ru (только кэш)')
    r.add_argument('--no-fixes', action='store_true', help='не предлагать готовые правки (фича 19)')
    s = sub.add_parser('segments')
    s.add_argument('paths', nargs='+')
    sub.add_parser('serve')
    a = ap.parse_args(argv)

    if a.cmd == 'run':
        from .pipeline import run
        job = run(collect(a.paths), Path(a.out), model=a.model, use_llm=not a.no_llm, norms_online=not a.offline, fixes=not a.no_fixes,
                  progress=lambda st: print(f'… {st}', flush=True))
        for f in job.files:
            print(f'  {f.status:16s} {f.name} {f.note}')
        print(f'\nЗамечаний: {len(job.findings)}, требований: {len(job.requirements)}, НПА: {len(job.norms)}, '
              f'{job.stats["seconds_total"]:.1f} с')
        for f in job.findings:
            if f.source == 'solver':
                print(f'- [{f.type}] {f.title}: {f.calculation}')
                for e in f.evidence:
                    print(f'      «{e.quote[:110]}» — {e.file}')
                for x in f.fixes:
                    print(f'      правка {x.group}{" ✓" if x.verified else " ?"}: {x.file}: «{x.old}» → «{x.new}» ({x.check_note})')
        print(f'\nРезультат: {a.out}/result.json, report.docx, review/*.docx')
    elif a.cmd == 'segments':
        from .ingest import ingest
        segs, st, _ = ingest(collect(a.paths))
        print(json.dumps([x.model_dump() for x in st], ensure_ascii=False, indent=1))
        print(f'{len(segs)} сегментов')
    elif a.cmd == 'serve':
        import uvicorn
        uvicorn.run('reviser.api:app', host='0.0.0.0', port=8000)


if __name__ == '__main__':
    main()
