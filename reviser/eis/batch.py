"""Пакетная проверка выгрузки: тот же конвейер, что для одного пакета, результат — в каталог."""
from __future__ import annotations

import time
from pathlib import Path

from .store import ROOT


def check_all(db, use_llm: bool = False, model: str | None = None, budget_rub: float | None = None,
              limit: int | None = None, norms_online: bool = True, fixes: bool = False, recheck: bool = False,
              root: Path = ROOT, log=print) -> dict:
    from ..pipeline import run
    q = "select reg_number from notices where status in ('downloaded','imported')"
    if not recheck:
        q += ' and reg_number not in (select reg_number from runs where status="done")'
    regs = [r[0] for r in db.execute(q + ' order by published desc' + (f' limit {int(limit)}' if limit else ''))]
    spent, done, failed = 0.0, 0, 0
    for i, reg in enumerate(regs, 1):
        if budget_rub is not None and spent >= budget_rub:
            log(f'  бюджет {budget_rub} ₽ исчерпан, остановка')
            break
        paths = [Path(r[0]) for r in db.execute('select path from files where reg_number=? and is_tz=1 and status="ok"', (reg,))]
        db.execute('delete from findings where reg_number=?', (reg,))
        db.execute('delete from norms where reg_number=?', (reg,))
        if not paths:
            db.execute("insert or replace into runs(reg_number,status,mode,files_in) values(?,'no_tz',?,0)",
                       (reg, 'llm' if use_llm else 'rules'))
            db.commit()
            continue
        t = time.perf_counter()
        try:
            job = run(paths, root / 'runs' / reg, model=model, use_llm=use_llm, norms_online=norms_online, fixes=fixes)
        except Exception as e:  # noqa: BLE001
            failed += 1
            db.execute("insert or replace into runs(reg_number,status,mode,error,files_in,seconds) values(?,'failed',?,?,?,?)",
                       (reg, 'llm' if use_llm else 'rules', f'{type(e).__name__}: {e}'[:300], len(paths), time.perf_counter() - t))
            db.commit()
            continue
        cost = (job.stats.get('llm') or {}).get('cost_rub', 0.0)
        spent += cost
        st = [f.status for f in job.files]
        db.execute('insert or replace into runs(reg_number,status,mode,files_in,parsed,scans,failed,requirements,findings,norms,'
                   'cost_rub,seconds) values(?,?,?,?,?,?,?,?,?,?,?,?)',
                   (reg, 'done', 'llm' if use_llm else 'rules', len(paths), sum(s in ('parsed', 'converted') for s in st),
                    st.count('skipped_graphic'), st.count('failed'), len(job.requirements), len(job.findings), len(job.norms),
                    cost, job.stats.get('seconds_total')))
        db.executemany('insert into findings values(?,?,?,?,?,?,?,?)',
                       [(reg, f.finding_id, f.type, f.severity, f.source, f.title,
                         ' | '.join(sorted({e.file for e in f.evidence})), int(bool(f.fixes))) for f in job.findings])
        db.executemany('insert into norms values(?,?,?,?,?)',
                       [(reg, n.code, n.type, n.status, n.replaced_by) for n in job.norms])
        db.commit()
        done += 1
        if i % 10 == 0 or i == len(regs):
            log(f'  {i}/{len(regs)}: проверено {done}, ошибок {failed}, потрачено {spent:.2f} ₽')
    return {'checked': done, 'failed': failed, 'cost_rub': round(spent, 2)}
