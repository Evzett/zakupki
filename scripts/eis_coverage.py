"""Отчёт о покрытии разбора (ZAKUP-88): сколько файлов выгрузки разобрано, сколько «скан» / «ошибка» и почему.

    .venv/bin/python scripts/eis_coverage.py                      # data/eis/packages (выгрузка ЕИС)
    .venv/bin/python scripts/eis_coverage.py путь/к/папке --files --out docs/eis-coverage-run.md
    .venv/bin/python scripts/eis_coverage.py --synthetic /tmp/dirty   # синтетический «грязный» корпус из тестов

Каждый файл прогоняется через reviser.ingest (тот же разбор, что в конвейере). Архивы, рядом с которыми нет папки
<имя>_files (её делает загрузчик ЕИС), распаковываются во временную папку тем же reviser.eis.download.unpack,
архив в архиве — тоже. Недокачанные *.part считаются ошибкой. LLM и сеть не нужны.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import warnings
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
warnings.filterwarnings('ignore', category=FutureWarning)

from reviser.eis.download import ARCHIVES, unpack  # noqa: E402
from reviser.ingest import ingest  # noqa: E402

CATS = ['разобран', 'скан', 'ошибка', 'неподдерживаемый', 'архив']
MAX_DEPTH = 3


def category(status: str, segments: int, note: str) -> str:
    if status in ('parsed', 'converted') and segments:
        return 'разобран'
    if status == 'skipped_graphic':
        return 'скан'
    if note.startswith('неподдерживаемый формат'):
        return 'неподдерживаемый'
    return 'ошибка'


def reason(cat: str, status: str, note: str) -> str:
    """Причина для группировки: без путей и подробностей исключения."""
    if cat == 'разобран':
        if status == 'converted':
            return 'сконвертирован в .docx' + ('; расширение не совпало с содержимым' if 'а внутри' in note else '')
        return 'разобран' + ('; расширение не совпало с содержимым' if 'а внутри' in note else '')
    if not note:
        return status
    m = re.match(r'^(\w+(?:Error|Exception)): ', note)
    if m:
        return m.group(1)
    if note.startswith('неподдерживаемый формат'):
        return note.split(':')[0]
    return note


def _files(d: Path) -> list[Path]:
    return sorted(p for p in d.iterdir() if p.is_file())


def scan(root: Path) -> list[dict]:
    """Строки отчёта: path, package, ext, status, category, reason, segments, note."""
    root = Path(root)
    rows: list[dict] = []
    tmp = Path(tempfile.mkdtemp(prefix='eis_coverage_'))

    def package_of(p: Path) -> str:
        rel = p.relative_to(root).parts
        return rel[0] if len(rel) > 1 else '.'

    def add(p: Path, shown: str, pkg: str, status: str, cat: str, note: str, segments: int = 0, why: str = '') -> None:
        rows.append({'path': shown, 'package': pkg, 'ext': p.suffix.lower() or '(нет)', 'status': status,
                     'category': cat, 'reason': why or reason(cat, status, note), 'segments': segments, 'note': note})

    def walk(d: Path, shown_base: str, pkg: str | None, depth: int) -> None:
        to_ingest = []
        for p in _files(d):
            shown = f'{shown_base}{p.name}'
            pk = pkg or package_of(p)
            suf = p.suffix.lower()
            if suf == '.part':
                add(p, shown, pk, 'failed', 'ошибка', 'недокачанный файл (.part) — обрыв при скачивании')
            elif suf in ARCHIVES:
                if (p.parent / (p.stem + '_files')).is_dir():       # загрузчик ЕИС уже распаковал рядом
                    add(p, shown, pk, 'archive', 'архив', 'распакован загрузчиком ЕИС', why='архив распакован')
                    continue
                if depth >= MAX_DEPTH:
                    add(p, shown, pk, 'failed', 'ошибка', f'архив глубже {MAX_DEPTH} уровней — не распакован')
                    continue
                dest = tmp / f'{len(rows)}_{p.stem}'
                try:
                    inner = unpack(p, dest)
                except Exception as exc:  # noqa: BLE001
                    add(p, shown, pk, 'failed', 'ошибка', f'архив не распакован: {type(exc).__name__}: {exc}'[:200],
                        why=f'архив не распакован ({type(exc).__name__})')
                    continue
                add(p, shown, pk, 'archive', 'архив', f'файлов внутри: {len(inner)}', why='архив распакован')
                walk(dest, f'{shown}/', pk, depth + 1)
            else:
                to_ingest.append((p, shown, pk))
        if to_ingest:
            _, statuses, _ = ingest([p for p, _, _ in to_ingest], tmp / f'work_{len(rows)}')
            for (p, shown, pk), st in zip(to_ingest, statuses):
                add(p, shown, pk, st.status, category(st.status, st.segments, st.note), st.note, st.segments)
        for sub in sorted(x for x in d.iterdir() if x.is_dir()):
            walk(sub, f'{shown_base}{sub.name}/', pkg, depth)

    try:
        walk(root, '', None, 0)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return rows


def to_markdown(rows: list[dict], title: str = 'Покрытие разбора', files: bool = False) -> str:
    docs = [r for r in rows if r['category'] != 'архив']
    cats = Counter(r['category'] for r in rows)
    pk = len({r['package'] for r in rows})
    L = [f'## {title}', '',
         f'Пакетов: {pk}; файлов-документов: {len(docs)} (архивов: {cats["архив"]}, их содержимое посчитано в документах).', '',
         '| Всего документов | Разобрано | Скан | Ошибка | Неподдерживаемый | Абзацев извлечено |',
         '| --- | --- | --- | --- | --- | --- |',
         f'| {len(docs)} | {cats["разобран"]} | {cats["скан"]} | {cats["ошибка"]} | {cats["неподдерживаемый"]} '
         f'| {sum(r["segments"] for r in docs)} |', '',
         '### По причинам', '', '| Категория | Причина | Файлов | Пример |', '| --- | --- | --- | --- |']
    groups: dict[tuple, list] = defaultdict(list)
    for r in rows:
        groups[(r['category'], r['reason'])].append(r)
    for (cat, why), rs in sorted(groups.items(), key=lambda kv: (CATS.index(kv[0][0]), -len(kv[1]))):
        L.append(f'| {cat} | {why} | {len(rs)} | {rs[0]["path"]} |')
    L += ['', '### По расширениям', '', '| Расширение | ' + ' | '.join(CATS) + ' | Всего |',
          '| --- |' + ' --- |' * (len(CATS) + 1)]
    by_ext: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        by_ext[r['ext']][r['category']] += 1
    for ext, c in sorted(by_ext.items(), key=lambda kv: -sum(kv[1].values())):
        L.append(f'| {ext} | ' + ' | '.join(str(c[k] or '') for k in CATS) + f' | {sum(c.values())} |')
    if files:
        L += ['', '### По файлам', '', '| Файл | Статус | Категория | Абзацев | Примечание |', '| --- | --- | --- | --- | --- |']
        L += [f'| {r["path"]} | {r["status"]} | {r["category"]} | {r["segments"]} | {r["note"].replace("|", "/")} |'
              for r in rows]
    return '\n'.join(L) + '\n'


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('path', nargs='?', default=str(ROOT / 'data' / 'eis' / 'packages'),
                    help='папка с файлами (по умолчанию data/eis/packages); подпапка первого уровня — пакет')
    ap.add_argument('--synthetic', metavar='DIR', help='собрать синтетический «грязный» корпус в DIR и посчитать по нему')
    ap.add_argument('--files', action='store_true', help='добавить таблицу по каждому файлу')
    ap.add_argument('--out', help='записать markdown в файл (иначе — в stdout)')
    ap.add_argument('--json', help='записать строки отчёта в JSON')
    a = ap.parse_args(argv)
    path, title = Path(a.path), 'Покрытие разбора: ' + a.path
    if a.synthetic:
        sys.path.insert(0, str(ROOT / 'tests'))
        from dirty_corpus import build
        path = Path(a.synthetic) / 'синтетика'
        cases = build(path)
        title = 'Покрытие разбора: синтетический корпус (tests/dirty_corpus.py)'
        for c in cases:
            if c.skip:
                print(f'пропущен {c.name}: {c.skip}', file=sys.stderr)
    if not path.is_dir():
        print(f'нет папки {path}: выгрузки ЕИС ещё нет (см. docs/eis.md) или укажите путь', file=sys.stderr)
        return 2
    import pymupdf
    pymupdf.TOOLS.mupdf_display_errors(False)          # «MuPDF error: …» в stdout портит markdown
    rows = scan(path)
    md = to_markdown(rows, title, a.files)
    if a.json:
        Path(a.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    if a.out:
        Path(a.out).write_text(md, encoding='utf-8')
        print(f'записано: {a.out}', file=sys.stderr)
    else:
        print(md)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
