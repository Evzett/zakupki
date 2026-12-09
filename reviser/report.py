"""Выходные документы: исходные .docx с настоящими комментариями Word + сводный отчёт .docx.

Комментарии — через python-docx >= 1.2 (Document.add_comment): библиотека сама создаёт comments.xml,
связи и якоря commentRangeStart/End, остальная разметка не трогается. Якорим на весь абзац.
Одно замечание = комментарий на КАЖДОЙ стороне противоречия (в разных файлах).
"""
from __future__ import annotations

import shutil
from collections import defaultdict
from pathlib import Path

from docx import Document
from docx.shared import Pt
from docx.table import _Cell

from .contracts import Finding, JobResult, Segment
from .fix import apply_fixes, apply_tracked_change, build_fixes, fix_text
from .texts import SEV_RU, TYPE_RU, sources_text



def _locate(doc, seg: Segment):
    loc = seg.loc
    if loc.kind == 'para' and loc.para is not None and loc.para < len(doc.paragraphs):
        return doc.paragraphs[loc.para]
    if loc.kind == 'table' and loc.table is not None and loc.table < len(doc.tables):
        tbl = doc.tables[loc.table]
        rows = tbl._tbl.tr_lst
        if loc.row < len(rows):
            tcs = rows[loc.row].tc_lst
            if loc.col < len(tcs):
                cell = _Cell(tcs[loc.col], tbl)
                paras = [p for p in cell.paragraphs if p.text.strip()] or cell.paragraphs
                return paras[min(loc.cell_para or 0, len(paras) - 1)]
    return None


def _comment_text(f: Finding, side: int, norms=None) -> str:
    other = [e for i, e in enumerate(f.evidence) if i != side]
    lines = [f'[{TYPE_RU.get(f.type, f.type)} · {SEV_RU[f.severity]}] {f.title}']
    for e in other:
        lines.append(f'Сравни: «{e.quote[:200]}» — {e.file}' + (f', {e.section[:60]}' if e.section else ''))
    if f.calculation:
        lines.append(f'Расчёт: {f.calculation}')
    if f.recommendation:
        lines.append(f'Рекомендация: {f.recommendation}')
    if f.fixes and f.fixes[0].verified:
        here = any(x.segment_id == f.evidence[side].segment_id for x in f.fixes)
        lines.append(fix_text(f) + (' — внесена в этот файл исправлением, примите её в Word' if here else ''))
    basis = sources_text(f, norms)
    if basis:
        lines.append(basis)
    return '\n'.join(lines)


def write_review(result: JobResult, segments: list[Segment], review_src: dict[str, Path], out_dir: Path) -> list[Path]:
    if out_dir.exists():
        shutil.rmtree(out_dir)          # не оставлять рецензии от прошлых прогонов
    out_dir.mkdir(parents=True, exist_ok=True)
    segs = {s.segment_id: s for s in segments}
    per_file: dict[str, list[tuple[Finding, int]]] = defaultdict(list)
    for f in result.findings:
        for i, e in enumerate(f.evidence):
            per_file[e.file].append((f, i))
    fixes_by_file: dict[str, list] = defaultdict(list)
    for fx in build_fixes(result.norms, segments):      # готовые замены отменённых НПА (ZAKUP-89)
        seg = segs.get(fx.segment_id)
        if seg:
            fixes_by_file[seg.file].append(fx)
    written = []
    applied: set[tuple[str, str]] = set()
    for fname, src in review_src.items():
        items = per_file.get(fname)
        fixes = fixes_by_file.get(fname)
        if not items and not fixes:
            continue
        dst = out_dir / (Path(fname).stem + '.docx')
        shutil.copyfile(src, dst)
        doc = Document(str(dst))
        if fixes:                                        # правки — до комментариев: перестройка абзаца
            apply_fixes(doc, fixes, segments)            # снесла бы якорь комментария
        for f, side in items or []:
            seg = segs.get(f.evidence[side].segment_id)
            para = _locate(doc, seg) if seg else None
            if para is None:
                continue
            runs = para.runs or [para.add_run('')]
            doc.add_comment(runs, text=_comment_text(f, side, result.norms), author='ИИ-ревизор', initials='ИИ')
            for x in f.fixes:
                key = (x.segment_id, x.old)
                if x.verified and x.segment_id == seg.segment_id and key not in applied:
                    applied.add(key)
                    apply_tracked_change(para, x.old, x.new)
        doc.save(str(dst))
        written.append(dst)
    return written


def write_summary(result: JobResult, path: Path) -> Path:
    doc = Document()
    doc.styles['Normal'].font.size = Pt(10)
    doc.add_heading('Отчёт ИИ-ревизора по пакету ТЗ', 0)
    doc.add_paragraph('Файлы: ' + '; '.join(f'{f.name} — {f.status}' + (f' ({f.note})' if f.note else '') for f in result.files))
    errs = sum(f.severity == 'error' for f in result.findings)
    doc.add_paragraph(f'Замечаний: {len(result.findings)} (ошибок {errs}). НПА найдено: {len(result.norms)}. '
                      f'Время проверки: {result.stats.get("seconds_total", 0):.1f} с.')
    fb = result.stats.get('extract_fallback')
    if fb:
        doc.add_paragraph(f'Внимание: LLM не ответил вовремя ({fb.get("reason")}), часть требований '
                          f'({fb.get("rule_requirements", 0)} из {fb.get("segments", 0)} сегментов) извлечена правилами.')
    doc.add_heading('Противоречия и замечания', 1)
    t = doc.add_table(rows=1, cols=5)
    t.style = 'Table Grid'
    for c, h in zip(t.rows[0].cells, ('Тип', 'Цитата А', 'Цитата Б', 'Расчёт', 'Рекомендация')):
        c.text = h
    for f in result.findings:
        row = t.add_row().cells
        row[0].text = f'{TYPE_RU.get(f.type, f.type)} ({SEV_RU[f.severity]})\n{f.title}'
        for i in (0, 1):
            if i < len(f.evidence):
                e = f.evidence[i]
                row[1 + i].text = f'«{e.quote[:250]}»\n{e.file}'
        row[3].text = f.calculation
        basis = sources_text(f, result.norms)
        row[4].text = (f.recommendation + (f'\n\n{fix_text(f)}' if f.fixes else '')
                       + (f'\n\n{basis}' if basis else ''))
    doc.add_heading('Нормативные документы', 1)
    t = doc.add_table(rows=1, cols=4)
    t.style = 'Table Grid'
    for c, h in zip(t.rows[0].cells, ('Документ', 'Статус', 'Упоминаний', 'Примечание / источник')):
        c.text = h
    for n in sorted(result.norms, key=lambda n: (n.status in ('active', 'unchecked'), n.code)):
        row = t.add_row().cells
        row[0].text, row[1].text, row[2].text = n.code, n.status, str(len(n.mentions))
        row[3].text = ' '.join(x for x in (n.note or '', n.replaced_by or '', n.source_url or '') if x)
    doc.save(str(path))
    return path
