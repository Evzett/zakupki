"""Пакетная проверка выгрузки: тот же конвейер, что для одного пакета, результат — в каталог (ZAKUP-84).

* Очередь — закупки со скачанными файлами, которые ещё не проверены или чьи файлы изменились с прошлой проверки
  (отпечаток `runs.files_hash`), и те, что упали в прошлый раз (сбой сети, 402 RouterAI); `recheck` — перепроверить все.
* Параллельные воркеры (`workers`): конвейер идёт в потоках, в SQLite пишет только главный поток.
* Падение посреди пакета ничего не портит: старые замечания закупки заменяются новыми в одной транзакции,
  а прерванная закупка просто остаётся в очереди и проверяется при следующем запуске.
* Режим массовой проверки: без Word-рецензий и сводного отчёта, только result.json.
* `Runner` — та же проверка в фоне на сервере (POST /api/eis/check); параметры запуска лежат в `<root>/batch.json`,
  и если сервер упал посреди проверки, при старте он продолжает её (`resume_interrupted`).
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime
from pathlib import Path

from .store import ROOT, connect


def tz_paths(db, reg: str) -> list[Path]:
    return [Path(r[0]) for r in db.execute(
        'select path from files where reg_number=? and is_tz=1 and status="ok" order by name', (reg,))]


def files_hash(db, reg: str) -> str:
    """Отпечаток файлов, которые идут в проверку: изменился состав или содержимое — пакет снова в очереди."""
    rows = db.execute('select name, sha256 from files where reg_number=? and is_tz=1 and status="ok" order by name, sha256',
                      (reg,)).fetchall()
    return hashlib.sha256('\n'.join(f'{n}|{h}' for n, h in rows).encode()).hexdigest()[:16]


def pending(db, recheck: bool = False, limit: int | None = None) -> list[str]:
    """Номера закупок в очереди, свежие первыми."""
    done = {r[0]: r[1] for r in db.execute("select reg_number, files_hash from runs where status in ('done','no_tz')")}
    out = []
    for (reg,) in db.execute("select reg_number from notices where status in ('downloaded','imported') "
                             'order by published desc, reg_number'):
        if recheck or reg not in done or done[reg] != files_hash(db, reg):
            out.append(reg)
            if limit and len(out) >= limit:
                break
    return out


def _save(db, reg: str, mode: str, fhash: str, n_paths: int, seconds: float, job=None, error: str | None = None) -> float:
    """Записать итог одной закупки (одна транзакция). Возвращает стоимость в рублях."""
    with db:
        db.execute('delete from findings where reg_number=?', (reg,))
        db.execute('delete from norms where reg_number=?', (reg,))
        if error is not None:
            db.execute("insert or replace into runs(reg_number,status,mode,error,files_in,seconds,files_hash) "
                       "values(?,'failed',?,?,?,?,?)", (reg, mode, error[:300], n_paths, seconds, fhash))
            return 0.0
        if job is None:
            db.execute("insert or replace into runs(reg_number,status,mode,files_in,files_hash) values(?,'no_tz',?,0,?)",
                       (reg, mode, fhash))
            return 0.0
        cost = float((job.stats.get('llm') or {}).get('cost_rub', 0.0) or 0.0)
        cost += float((job.stats.get('semantic') or {}).get('cost_rub', 0.0) or 0.0)
        st = [f.status for f in job.files]
        db.execute('insert or replace into runs(reg_number,status,mode,files_in,parsed,scans,failed,requirements,findings,norms,'
                   'cost_rub,seconds,files_hash) values(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                   (reg, 'done', mode, n_paths, sum(s in ('parsed', 'converted') for s in st),
                    st.count('skipped_graphic'), st.count('failed'), len(job.requirements), len(job.findings), len(job.norms),
                    cost, job.stats.get('seconds_total', seconds), fhash))
        db.executemany('insert into findings values(?,?,?,?,?,?,?,?)',
                       [(reg, f.finding_id, f.type, f.severity, f.source, f.title,
                         ' | '.join(sorted({e.file for e in f.evidence})), int(bool(f.fixes))) for f in job.findings])
        db.executemany('insert into norms values(?,?,?,?,?)',
                       [(reg, n.code, n.type, n.status, n.replaced_by) for n in job.norms])
    return cost


def check_all(db, use_llm: bool = False, model: str | None = None, budget_rub: float | None = None,
              limit: int | None = None, norms_online: bool = True, fixes: bool = False, recheck: bool = False,
              root: Path = ROOT, log=print, workers: int = 1, reports: bool = False,
              progress=None, stop: threading.Event | None = None) -> dict:
    """progress(dict) — вызывается после каждой закупки (для фонового запуска); stop — остановить после текущих."""
    from ..pipeline import run
    regs = pending(db, recheck, limit)
    mode = 'llm' if use_llm else 'rules'
    state = {'total': len(regs), 'checked': 0, 'failed': 0, 'no_tz': 0, 'cost_rub': 0.0, 'stopped': None}
    workers = max(1, int(workers or 1))

    def one(reg: str, paths: list[Path]):
        t = time.perf_counter()
        try:
            job = run(paths, root / 'runs' / reg, model=model, use_llm=use_llm, norms_online=norms_online,
                      fixes=fixes, reports=reports)
            return job, None, time.perf_counter() - t
        except Exception as e:  # noqa: BLE001 — одна битая закупка не останавливает выгрузку
            return None, f'{type(e).__name__}: {e}', time.perf_counter() - t

    queue = iter(regs)
    running: dict = {}
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='eis-check') as pool:
        while True:
            while len(running) < workers and not state['stopped']:
                if stop is not None and stop.is_set():
                    state['stopped'] = 'по запросу'
                    break
                if budget_rub is not None and state['cost_rub'] >= budget_rub:
                    state['stopped'] = f'бюджет {budget_rub} ₽ исчерпан'
                    log(f'  {state["stopped"]}, остановка')
                    break
                reg = next(queue, None)
                if reg is None:
                    break
                paths, fhash = tz_paths(db, reg), files_hash(db, reg)
                if not paths:
                    _save(db, reg, mode, fhash, 0, 0.0)
                    state['no_tz'] += 1
                    continue
                running[pool.submit(one, reg, paths)] = (reg, fhash, len(paths))
            if not running:
                break
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for fut in finished:
                reg, fhash, n = running.pop(fut)
                job, err, sec = fut.result()
                state['cost_rub'] += _save(db, reg, mode, fhash, n, sec, job, err)
                state['failed' if err else 'checked'] += 1
                done = state['checked'] + state['failed'] + state['no_tz']
                if progress:
                    progress({**state, 'current': reg})
                if done % 10 == 0 or done == state['total']:
                    log(f'  {done}/{state["total"]}: проверено {state["checked"]}, ошибок {state["failed"]}, '
                        f'потрачено {state["cost_rub"]:.2f} ₽')
    state['cost_rub'] = round(state['cost_rub'], 2)
    return state


class Runner:
    """Одна фоновая проверка выгрузки на сервер. Состояние — в памяти, параметры — в <root>/batch.json."""

    PARAMS = ('use_llm', 'model', 'budget_rub', 'limit', 'norms_online', 'recheck', 'workers')

    def __init__(self):
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.state: dict = {'state': 'idle'}

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def status(self) -> dict:
        return dict(self.state)

    def start(self, root: Path = ROOT, **params) -> dict:
        params = {k: v for k, v in params.items() if k in self.PARAMS}
        with self._lock:
            if self.running():
                raise RuntimeError('проверка выгрузки уже идёт')
            root = Path(root)
            db = connect(root)
            total = len(pending(db, params.get('recheck', False), params.get('limit')))
            db.close()
            self._stop.clear()
            self.state = {'state': 'running', 'params': params, 'total': total, 'checked': 0, 'failed': 0, 'no_tz': 0,
                          'cost_rub': 0.0, 'current': None, 'started_at': _now(), 'finished_at': None, 'error': None}
            _write_marker(root, {'state': 'running', 'params': params, 'started_at': self.state['started_at']})
            self._thread = threading.Thread(target=self._work, args=(root, params), daemon=True, name='eis-batch')
            self._thread.start()
            return self.status()

    def stop(self) -> dict:
        if self.running():
            self._stop.set()
            self.state['state'] = 'stopping'
        return self.status()

    def _work(self, root: Path, params: dict):
        db = connect(root)
        try:
            res = check_all(db, root=root, log=lambda *_: None, progress=self.state.update, stop=self._stop, **params)
            self.state.update(res, state='stopped' if res.get('stopped') else 'done', current=None)
        except Exception as e:  # noqa: BLE001
            self.state.update(state='failed', error=f'{type(e).__name__}: {e}'[:300], current=None)
        finally:
            db.close()
            self.state['finished_at'] = _now()
            # «running» в маркере остаётся только при падении процесса — по нему resume_interrupted и продолжает
            _write_marker(root, {'state': self.state['state'], 'params': params, 'started_at': self.state['started_at'],
                                 'finished_at': self.state['finished_at']})


RUNNER = Runner()


def resume_interrupted(root: Path = ROOT, runner: Runner = RUNNER) -> bool:
    """Сервер упал посреди фоновой проверки — продолжить с теми же параметрами (уже проверенные пропускаются)."""
    marker = Path(root) / 'batch.json'
    try:
        m = json.loads(marker.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    if m.get('state') != 'running' or runner.running():
        return False
    params = {**m.get('params', {}), 'recheck': False}   # перепроверять заново всё после падения не нужно
    runner.start(root, **params)
    return True


def _write_marker(root: Path, data: dict):
    Path(root).mkdir(parents=True, exist_ok=True)
    (Path(root) / 'batch.json').write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')


def _now() -> str:
    return datetime.now().isoformat(timespec='seconds')
