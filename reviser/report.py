"""Выходные документы: исходные .docx с настоящими комментариями Word + сводный отчёт .docx/.pdf (docxtpl).

Комментарии — через python-docx >= 1.2 (Document.add_comment): библиотека сама создаёт comments.xml,
связи и якоря commentRangeStart/End, остальная разметка не трогается. Якорим на весь абзац.
Одно замечание = комментарий на КАЖДОЙ стороне противоречия (в разных файлах).
"""
from __future__ import annotations

import shutil
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.table import _Cell

from .contracts import Finding, JobResult, Segment
from .fix import apply_fixes, apply_tracked_change, build_fixes, fix_text
from .texts import SEV_RU, TYPE_RU, card_title, short_file, sources, sources_text, where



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


# ---------- сводный отчёт (ZAKUP-23): шаблон docxtpl -> .docx, LibreOffice -> .pdf ----------

TEMPLATE = Path(__file__).resolve().parent / 'templates' / 'report.docx'   # исходник: scripts/make_report_template.py

SEV_COLOR = {'error': 'E5484D', 'warning': 'B7791F', 'review': '7B5CF0'}
NORM_RU = {'active': 'действует', 'cancelled': 'отменён', 'replaced': 'заменён', 'not_found': 'не найден',
           'unchecked': 'не проверен'}
NORM_COLOR = {'active': '2F855A', 'cancelled': 'E5484D', 'replaced': 'E5484D', 'not_found': 'B7791F',
              'unchecked': '80868F'}
FILE_RU = {'parsed': 'прочитан', 'converted': 'прочитан (сконвертирован)', 'skipped_graphic': 'скан — текста нет',
           'failed': 'не открылся'}
_NORM_RANK = {'cancelled': 0, 'replaced': 0, 'not_found': 1, 'unchecked': 2, 'active': 3}


def _rt(text: str = '', **kw):
    from docxtpl import RichText
    rt = RichText()
    if text:
        rt.add(text, **kw)
    return rt


def _date(v) -> str:
    if not v:
        return '—'
    if isinstance(v, str):
        try:
            v = datetime.fromisoformat(v)
        except ValueError:
            return v
    return v.strftime('%d.%m.%Y %H:%M') if isinstance(v, datetime) else v.strftime('%d.%m.%Y')


def _quote(tpl, e, segs: dict[str, Segment]):
    if e is None:
        return _rt('—', color='80868F')
    rt = _rt(f'«{e.quote[:400]}»')
    w = where(segs.get(e.segment_id), e.section)
    rt.add('\n' + short_file(e.file) + (f', {w}' if w else ''), color='80868F', size=16)
    return rt


def _recommendation(tpl, f: Finding, norms):
    rt = _rt(f.recommendation)
    sep = '\n\n' if f.recommendation else ''
    if f.fixes:
        rt.add(sep + fix_text(f), bold=True)
        sep = '\n\n'
    links = [x for x in sources(f, norms) if x['kind'] in ('law', 'norm', 'fas')][:3]
    if links:
        rt.add(sep + 'Основание: ', color='80868F', size=16)
        for i, x in enumerate(links):
            if i:
                rt.add('; ', color='80868F', size=16)
            if x.get('url'):
                rt.add(x['title'], url_id=tpl.build_url_id(x['url']), color='7B5CF0', underline=True, size=16)
            else:
                rt.add(x['title'], color='80868F', size=16)
    return rt


def _unchecked(result: JobResult) -> list[str]:
    out = []
    for f in result.files:
        if f.status == 'skipped_graphic':
            out.append(f'«{f.name}» — скан или картинка без текстового слоя: сверьте вручную.')
        elif f.status == 'failed':
            out.append(f'«{f.name}» — файл не открылся' + (f' ({f.note})' if f.note else '') + '.')
    by = defaultdict(list)
    for n in result.norms:
        by[n.status].append(n.code)
    if by['unchecked']:
        out.append('Статус не проверялся (нет сети и кэша справочника): ' + ', '.join(sorted(by['unchecked'])) + '.')
    if by['not_found']:
        out.append('Не нашли в справочнике — проверьте обозначение: ' + ', '.join(sorted(by['not_found'])) + '.')
    fb = result.stats.get('extract_fallback')
    if fb:
        out.append(f'Языковая модель не ответила вовремя ({fb.get("reason")}): требования из '
                   f'{fb.get("rule_requirements", 0)} из {fb.get("segments", 0)} фрагментов извлечены правилами, '
                   f'часть числовых противоречий могла не найтись.')
    return out


def summary_context(tpl, result: JobResult, segments: list[Segment] | None = None, meta: dict | None = None) -> dict:
    """Данные для шаблона templates/report.docx: шапка, сводка, противоречия, НПА, «не удалось проверить»."""
    meta = meta or {}
    segs = {s.segment_id: s for s in segments or []}
    findings = result.findings

    files = [{'name': f.name, 'segments': f.segments or '—', 'note': f.note,
              'status': _rt(FILE_RU.get(f.status, f.status),
                            color='E5484D' if f.status == 'failed' else 'B7791F' if f.status == 'skipped_graphic' else None)}
             for f in result.files]

    by = defaultdict(lambda: {'error': 0, 'warning': 0, 'review': 0})
    for f in findings:
        by[f.type][f.severity] += 1
    by_type = sorted(({'name': TYPE_RU.get(k, k), **v, 'total': sum(v.values())} for k, v in by.items()),
                     key=lambda r: (-r['error'], -r['total'], r['name']))
    totals = {k: sum(r[k] for r in by_type) for k in ('error', 'warning', 'review', 'total')}

    head = _rt()
    if findings:
        head.add(f'Замечаний: {len(findings)}', bold=True)
        parts = [(totals['error'], 'ошибок', 'error'), (totals['warning'], 'предупреждений', 'warning'),
                 (totals['review'], 'на проверку', 'review')]
        head.add(' — ')
        for i, (n, label, sev) in enumerate(p for p in parts if p[0]):
            head.add((', ' if i else '') + f'{label} {n}', color=SEV_COLOR[sev], bold=sev == 'error')
        head.add('. ')
    else:
        head.add('Замечаний нет. ', bold=True)
    bad = sum(n.status in ('cancelled', 'replaced') for n in result.norms)
    head.add(f'НПА в пакете: {len(result.norms)}' + (f', из них недействующих {bad}' if bad else '') + '.')

    rows = []
    for n, f in enumerate(findings, 1):
        issue = _rt(f'{TYPE_RU.get(f.type, f.type)} · {SEV_RU[f.severity]}', bold=True, color=SEV_COLOR[f.severity],
                    size=17)
        issue.add('\n' + card_title(f))
        ev = f.evidence
        rows.append({'n': n, 'issue': issue, 'calculation': f.calculation or '—',
                     'quote_a': _quote(tpl, ev[0] if ev else None, segs),
                     'quote_b': _quote(tpl, ev[1] if len(ev) > 1 else None, segs),
                     'recommendation': _recommendation(tpl, f, result.norms)})

    norms = []
    for nr in sorted(result.norms, key=lambda n: (_NORM_RANK.get(n.status, 9), n.code)):
        places = []
        for sid in nr.mentions:
            s = segs.get(sid)
            if s:
                w = where(s)
                places.append(short_file(s.file) + (f', {w}' if w else ''))
        places = list(dict.fromkeys(places))
        if nr.status == 'replaced':
            action = f'заменить на {nr.replaced_by}' if nr.replaced_by else 'заменить действующим документом'
        elif nr.status == 'cancelled':
            action = 'убрать ссылку или заменить действующим' + (f' ({nr.replaced_by})' if nr.replaced_by else '')
        elif nr.status == 'not_found':
            action = 'проверьте обозначение и год редакции'
        else:
            action = '—'
        if nr.note and nr.status != 'active':
            action += f'. {nr.note}'
        link = (_rt(nr.source_url.split('//')[-1][:45], url_id=tpl.build_url_id(nr.source_url), color='7B5CF0',
                    underline=True) if nr.source_url else _rt('—', color='80868F'))
        norms.append({'code': nr.code, 'action': action, 'link': link,
                      'status': _rt(NORM_RU.get(nr.status, nr.status), color=NORM_COLOR.get(nr.status), bold=True),
                      'mentions': '; '.join(places[:4]) + (f' и ещё {len(places) - 4}' if len(places) > 4 else '')
                                  or '—'})

    checked = sum(f.status in ('parsed', 'converted') for f in result.files)
    title = meta.get('title') or (f'Пакет из {len(result.files)} файлов' if result.files else 'Пакет ТЗ')
    secs = result.stats.get('seconds_total')
    return {'title': title,
            'purchase': f'№ {meta["purchase_number"]}' if meta.get('purchase_number') else 'номер не найден',
            'customer': meta.get('customer') or '—',
            'checked': _date(meta.get('checked_at')) + (f' · {secs:.0f} с' if secs else '')
                       + f' · прочитано файлов {checked} из {len(result.files)}',
            'date': _date(datetime.now()),
            'scope': meta.get('scope') or 'все замечания',
            'files': files, 'headline': head, 'by_type': by_type, 'totals': totals,
            'findings': rows, 'norms': norms, 'unchecked': [_rt(x) for x in _unchecked(result)]}


def write_summary(result: JobResult, path: Path, segments: list[Segment] | None = None,
                  meta: dict | None = None) -> Path:
    """Сводный отчёт .docx по шаблону templates/report.docx (оформление правится в Word, не в коде)."""
    from docxtpl import DocxTemplate
    tpl = DocxTemplate(str(TEMPLATE))
    tpl.render(summary_context(tpl, result, segments, meta), autoescape=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    tpl.save(str(path))
    _grayscale(path)
    return path


def _grayscale(path: Path) -> None:
    """Отчёт печатают на ч/б принтере и подшивают: все цвета текста, заливок и рамок — в оттенки серого.
    Важность замечания видна словом («Ошибка», «Проверить») и жирным, а не цветом."""
    import re
    import zipfile

    def gray(m: re.Match) -> str:
        v = m.group(2)
        if not re.fullmatch(r'[0-9A-Fa-f]{6}', v):
            return m.group(0)
        r, g, b = (int(v[i:i + 2], 16) for i in (0, 2, 4))
        y = round(0.299 * r + 0.587 * g + 0.114 * b)
        if 'fill' not in m.group(1):
            y = min(y, 0x60)                  # цветной текст — тёмно-серым, чтобы читался на печати
        return f'{m.group(1)}"{y:02X}{y:02X}{y:02X}"'

    rx = re.compile(r'(w:(?:color w:val|fill|color)=)"([^"]+)"')
    tmp = path.with_suffix('.tmp')
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.startswith('word/') and item.filename.endswith('.xml'):
                text = data.decode('utf-8')
                text = rx.sub(gray, text)
                text = re.sub(r'w:themeColor="[^"]+"', '', text)     # цвет темы перекрыл бы серый
                data = text.encode('utf-8')
            zout.writestr(item, data)
    tmp.replace(path)


class PdfUnavailable(RuntimeError):
    """Нет LibreOffice или он не смог сконвертировать — PDF не будет, .docx остаётся."""


def write_pdf(docx_path: Path) -> Path:
    """Тот же отчёт в PDF: soffice --headless --convert-to pdf; кладём рядом с .docx."""
    import subprocess
    import tempfile

    from .ingest import soffice_convert

    dst = docx_path.with_suffix('.pdf')
    if dst.exists() and dst.stat().st_mtime >= docx_path.stat().st_mtime:
        return dst
    # во временную папку и атомарный rename: два одновременных скачивания не отдадут недописанный файл
    tmp = Path(tempfile.mkdtemp(prefix='pdf_', dir=docx_path.parent))
    try:
        try:
            out = soffice_convert(docx_path, tmp, 'pdf', timeout=120, isolated=True)
        except (OSError, subprocess.SubprocessError) as e:
            raise PdfUnavailable(f'LibreOffice не сконвертировал отчёт: {e}') from e
        if out is None:                       # нет LibreOffice — на Windows-ноутбуке через MS Word
            from .ingest import msword_pdf
            try:
                out = msword_pdf(docx_path, tmp)
            except (OSError, subprocess.SubprocessError) as e:
                raise PdfUnavailable(f'Word не сконвертировал отчёт: {e}') from e
        if out is None:
            raise PdfUnavailable('Нет ни LibreOffice, ни MS Word — PDF недоступен, скачайте .docx')
        out.replace(dst)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return dst
