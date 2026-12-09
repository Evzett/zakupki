"""Оценка места на диске под выгрузку ЕИС и проверка свободного места перед стартом.

Пока скачано мало (меньше MIN_SAMPLE закупок), берём ориентир из docs/eis-dataset.md §4.1: ~8 файлов на закупку,
~1,2 МБ на файл (100 тыс. файлов ≈ 70–150 ГБ). Когда накопится выборка — средний объём закупки по каталогу.
"""
from __future__ import annotations

import shutil
from pathlib import Path

FILES_PER_NOTICE = 8
MB_PER_FILE = 1.2
MIN_SAMPLE = 20
RESERVE = 1.3          # запас к оценке: распаковка архивов, журнал, SQLite, результаты проверки
MIN_FREE_GB = 5        # ниже этого скачивание останавливается


def free_bytes(root: Path) -> int:
    p = Path(root)
    while not p.exists():  # папки ещё нет — смотрим ближайшего существующего родителя
        p = p.parent
    return shutil.disk_usage(p).free


def estimate(db, root: Path, pending: int | None = None, target_files: int | None = None) -> dict:
    """Сколько места займёт очередь закупок (`pending`, по умолчанию — все нескачанные) и `target_files` файлов."""
    from .download import PENDING
    if pending is None:
        q = ','.join('?' * len(PENDING))
        pending = db.execute(f'select count(*) from notices where status in ({q})', PENDING).fetchone()[0]
    n_done, files, used = db.execute(
        "select count(distinct reg_number), count(*), coalesce(sum(size),0) from files "
        "where status in ('ok','duplicate','skipped') and from_archive is null").fetchone()
    unpacked = db.execute("select coalesce(sum(size),0) from files where from_archive is not null").fetchone()[0]
    measured = n_done >= MIN_SAMPLE
    if measured:
        per_notice = (used + unpacked) / n_done
        per_file = (used + unpacked) / max(files, 1)
    else:
        per_file = MB_PER_FILE * 2**20
        per_notice = FILES_PER_NOTICE * per_file
    need = int(pending * per_notice * RESERVE)
    free = free_bytes(root)
    fits = free - need >= MIN_FREE_GB * 2**30
    gb = lambda b: round(b / 2**30, 1)  # noqa: E731
    out = {'pending': pending, 'measured': measured, 'sample_notices': n_done,
           'mb_per_notice': round(per_notice / 2**20, 1), 'mb_per_file': round(per_file / 2**20, 2),
           'need_gb': gb(need), 'free_gb': gb(free), 'used_gb': gb(used + unpacked), 'fits': fits}
    text = (f'Место на диске: в очереди {pending} закупок × {out["mb_per_notice"]} МБ '
            f'({"по уже скачанным: " + str(n_done) if measured else "ориентир, пока скачано мало"}) × запас {RESERVE} '
            f'≈ {out["need_gb"]} ГБ; свободно {out["free_gb"]} ГБ; уже занято выгрузкой {out["used_gb"]} ГБ.')
    if target_files:
        out['target_files'] = target_files
        out['target_gb'] = gb(target_files * per_file * RESERVE)
        out['target_fits'] = free - target_files * per_file * RESERVE >= MIN_FREE_GB * 2**30
        text += f' На {target_files} файлов ≈ {out["target_gb"]} ГБ — ' + ('места хватит.' if out['target_fits'] else 'места НЕ хватит.')
    text += ' Под очередь хватает.' if fits else f' Под очередь НЕ ХВАТАЕТ (нужно ещё {MIN_FREE_GB} ГБ запаса сверх оценки).'
    out['text'] = text
    return out
