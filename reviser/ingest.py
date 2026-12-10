"""Разбор пакета: DOCX (абзацы и таблицы по порядку, с координатами), DOC, текстовый PDF.

.doc -> .docx через LibreOffice headless (soffice), если установлен: тогда сохраняются таблицы
и на файл можно повесить комментарии Word. Без LibreOffice — запасной путь antiword (только текст,
loc.kind='text', рецензия для такого файла не строится; это честно пишется в FileStatus.note).
Графические PDF (план, скан сертификата) и DOCX из одних картинок помечаются skipped_graphic, а не пропускаются молча.
.rtf (в ЕИС бывает в cp1251) идёт тем же путём через LibreOffice, что и .doc.
Тип файла сверяется с содержимым: PDF с расширением .docx разбирается как PDF, с пометкой в примечании.
Пустой, обрезанный, защищённый паролем файл -> failed с понятной причиной (ZAKUP-88, docs/eis-coverage.md).
На Windows без LibreOffice .doc конвертируется установленным MS Word (COM), до отката на antiword.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn

from .contracts import FileStatus, Loc, Segment
from .normalize import normalize

MIN_PDF_CHARS_PER_PAGE = 200
# У чертежа (план школы) много коротких подписей и размеров: средняя длина строки ~6 символов,
# у обычного текста — десятки. Такая страница не проверяется, как и скан.
MIN_PDF_AVG_LINE = 15.0

_T, _BR_TAB = qn('w:t'), {qn('w:tab'), qn('w:br'), qn('w:cr')}

ARCHIVES = {'.zip', '.rar', '.7z'}
# LibreOffice сам различает .doc / .rtf / .docx внутри файла; .odt — решения ФАС в ЕИС бывают в OpenDocument
_VIA_OFFICE = {'.doc', '.rtf', '.odt'}
_MAGIC = ((b'%PDF', '.pdf'), (b'\xd0\xcf\x11\xe0', '.doc'), (b'{\\rtf', '.rtf'), (b'PK\x03\x04', '.docx'))
_KIND_RU = {'.pdf': 'PDF', '.doc': 'документ Word 97-2003', '.rtf': 'RTF', '.docx': 'DOCX', '.odt': 'ODT'}


class Unreadable(Exception):
    """Файл не прочитать по понятной причине; текст исключения — готовое примечание к FileStatus."""


def _kind(p: Path, suf: str) -> tuple[str, str]:
    """Как разбирать файл: по содержимому, если расширение врёт. Возвращает (тип, примечание)."""
    with open(p, 'rb') as f:
        head = f.read(8)
    if not head:
        raise Unreadable('пустой файл (0 байт) — не проверялся')
    real = next((k for m, k in _MAGIC if head.startswith(m)), None)
    if real is None or real == suf or suf in ARCHIVES or (suf in _VIA_OFFICE and real in _VIA_OFFICE | {'.docx'}):
        return suf, ''
    return real, f'расширение {suf or "отсутствует"}, а внутри {_KIND_RU[real]} — разобран как {real}'


def _explain(exc: Exception, kind: str) -> str:
    """Понятная причина вместо имени исключения библиотеки."""
    name = type(exc).__name__
    if kind == '.docx' and name in ('PackageNotFoundError', 'BadZipFile', 'KeyError', 'XMLSyntaxError'):
        return f'DOCX повреждён или обрезан — не открывается ({name})'
    if kind == '.pdf' and name in ('FileDataError', 'EmptyFileError', 'RuntimeError'):
        return f'PDF повреждён — не открывается ({name})'
    return f'{name}: {exc}'


def _has_images(docx: Path) -> bool:
    try:
        with zipfile.ZipFile(docx) as z:
            return any(n.startswith('word/media/') for n in z.namelist())
    except (OSError, zipfile.BadZipFile):
        return False


def _no_text_status(name: str, docx: Path) -> FileStatus:
    if _has_images(docx):
        return FileStatus(name=name, status='skipped_graphic',
                          note='в документе нет текста, только картинки (скан) — не проверялся')
    return FileStatus(name=name, status='failed', note='пустой документ: текста нет — не проверялся')


def _text(el) -> str:
    """Текст абзаца: табуляции и разрывы строк — пробелом, иначе слова по обе стороны склеиваются."""
    parts = []
    for e in el.iter():
        if e.tag == _T:
            parts.append(e.text or '')
        elif e.tag in _BR_TAB:
            parts.append(' ')
    return re.sub(r'[ \t\u00a0]{2,}', ' ', ''.join(parts)).strip()


def parse_docx(path: Path, file_label: str | None = None) -> list[Segment]:
    """Обход тела документа по порядку. Строка таблицы «параметр | требование» -> section = левая ячейка."""
    doc = Document(str(path))
    name = file_label or path.name
    segs: list[Segment] = []
    p_idx = t_idx = 0
    heading = ''
    body = doc.element.body
    for el in body.iterchildren():
        if el.tag == qn('w:p'):
            txt = _text(el)
            if txt:
                if len(txt) < 120 and (txt.isupper() or re.match(r'^\d+(\.\d+)*\.?\s', txt) or txt.endswith(':')):
                    heading = txt
                segs.append(Segment(segment_id=f'{name}#p{p_idx}', file=name, section=heading,
                                    loc=Loc(kind='para', para=p_idx), text=txt))
            p_idx += 1
        elif el.tag == qn('w:tbl'):
            for r_i, tr in enumerate(el.iter(qn('w:tr'))):
                cells = [tc for tc in tr if tc.tag == qn('w:tc')]
                texts = [_text(tc) for tc in cells]
                section = next((t for t in texts[:2] if t and not t.isdigit()), heading)
                for c_i, tc in enumerate(cells):
                    paras = [p for p in tc.iter(qn('w:p'))]
                    for cp_i, p in enumerate(paras):
                        txt = _text(p)
                        if txt:
                            segs.append(Segment(
                                segment_id=f'{name}#t{t_idx}r{r_i}c{c_i}p{cp_i}', file=name, section=section[:200],
                                loc=Loc(kind='table', table=t_idx, row=r_i, col=c_i, cell_para=cp_i), text=txt))
            t_idx += 1
    return segs


def find_soffice() -> str | None:
    """Путь к LibreOffice (soffice) или None; его же показывает GET /api/health."""
    soffice = shutil.which('soffice') or shutil.which('libreoffice')
    for cand in (r'C:\Program Files\LibreOffice\program\soffice.exe', r'C:\Program Files (x86)\LibreOffice\program\soffice.exe'):
        if not soffice and Path(cand).exists():
            soffice = cand
    return soffice


def have_msword() -> bool:
    """Есть ли MS Word для COM-конвертации (Windows). Тот же запасной путь, что у convert_doc_msword."""
    if os.name != 'nt':
        return False
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, 'Word.Application'))
        return True
    except OSError:
        return False


def have_converter() -> bool:
    """Можно ли перевести .doc/.rtf в DOCX: LibreOffice или (на Windows) MS Word."""
    return bool(find_soffice()) or have_msword()


def soffice_convert(path: Path, out_dir: Path, fmt: str, timeout: int = 180, isolated: bool = False) -> Path | None:
    """soffice --headless --convert-to {fmt}: .doc -> .docx при разборе, отчёт .docx -> .pdf (ZAKUP-23).

    isolated — свой временный профиль LibreOffice на вызов: нужен, когда конвертаций несколько одновременно
    (PDF отчёта; разбор .doc — пакеты проверяются в REVISER_WORKERS потоков, выгрузка ЕИС — тоже). С общим
    профилем параллельные soffice мешают друг другу: в прогоне выгрузки ЕИС 11.12 в 6 потоков упало 614 .doc,
    по одному те же файлы конвертируются.
    None — LibreOffice не установлен или не создал файл; сбой процесса — исключение subprocess.
    """
    soffice = find_soffice()
    if not soffice:
        return None
    profile = Path(tempfile.mkdtemp(prefix='lo_', dir=out_dir)).resolve() if isolated else None
    env = [f'-env:UserInstallation={profile.as_uri()}'] if profile else []
    try:
        subprocess.run([soffice, *env, '--headless', '--convert-to', fmt, '--outdir', str(out_dir), str(path)],
                       check=True, capture_output=True, timeout=timeout)
    finally:
        if profile:
            shutil.rmtree(profile, ignore_errors=True)
    out = out_dir / (path.stem + '.' + fmt.split(':')[0])
    return out if out.exists() else None


def convert_doc(path: Path, out_dir: Path) -> Path | None:
    return soffice_convert(path, out_dir, 'docx', isolated=True)


_WORD_PS = r"""
$ErrorActionPreference = 'Stop'
$w = New-Object -ComObject Word.Application
try {
    $w.Visible = $false; $w.DisplayAlerts = 0
    $d = $w.Documents.Open($env:REVISER_SRC, $false, $true)
    $d.SaveAs2($env:REVISER_DST, 16)
    $d.Close($false)
} finally { $w.Quit() }
"""


def msword_pdf(path: Path, out_dir: Path) -> Path | None:
    """Отчёт .docx -> .pdf через установленный MS Word (Windows без LibreOffice). Формат 17 — wdFormatPDF."""
    if not have_msword():
        return None
    out = (out_dir / (path.stem + '.pdf')).resolve()
    env = dict(os.environ, REVISER_SRC=str(path.resolve()), REVISER_DST=str(out))
    subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', _WORD_PS.replace('SaveAs2($env:REVISER_DST, 16)', 'SaveAs2($env:REVISER_DST, 17)')],
                   check=True, capture_output=True, timeout=180, env=env)
    return out if out.exists() else None


def convert_doc_msword(path: Path, out_dir: Path) -> Path | None:
    """Запасной путь для Windows-ноутбука без LibreOffice: установленный MS Word через COM."""
    if os.name != 'nt':
        return None
    out = (out_dir / (path.stem + '.docx')).resolve()
    env = dict(os.environ, REVISER_SRC=str(path.resolve()), REVISER_DST=str(out))
    try:
        subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-Command', _WORD_PS],
                       check=True, capture_output=True, timeout=180, env=env)
    except (OSError, subprocess.SubprocessError):
        return None
    return out if out.exists() else None


def parse_doc_text_fallback(path: Path) -> list[Segment]:
    antiword = shutil.which('antiword')
    if not antiword:
        raise RuntimeError('нет LibreOffice и antiword для .doc')
    raw = subprocess.run([antiword, '-m', 'UTF-8.txt', str(path)], capture_output=True, timeout=120).stdout.decode('utf-8', 'replace')
    # antiword рисует таблицы ASCII-рамкой: склеиваем строки ячеек по последнему столбцу
    lines = [re.sub(r'\s*\|\s*', ' | ', ln).strip(' |') for ln in raw.splitlines()]
    blocks, cur = [], []
    for ln in lines:
        if not ln.strip():
            if cur:
                blocks.append(' '.join(cur))
                cur = []
            continue
        cur.append(ln)
    if cur:
        blocks.append(' '.join(cur))
    return [Segment(segment_id=f'{path.name}#x{i}', file=path.name, loc=Loc(kind='text', para=i), text=b)
            for i, b in enumerate(blocks) if b.strip()]


def _pdf_page_is_text(blocks: list) -> bool:
    text = ''.join(b[4] for b in blocks if b[6] == 0)
    chars = sum(not ch.isspace() for ch in text)
    lines = [ln for ln in text.split('\n') if ln.strip()]
    return chars >= MIN_PDF_CHARS_PER_PAGE and chars / max(1, len(lines)) >= MIN_PDF_AVG_LINE


def parse_pdf(path: Path) -> tuple[list[Segment], bool]:
    """Сегменты текстовых страниц; graphic=True, если текстовых страниц нет (скан, чертёж)."""
    import pymupdf
    segs = []
    with pymupdf.open(str(path)) as doc:
        if doc.needs_pass:
            raise Unreadable('PDF защищён паролем — не проверялся; нужен файл без пароля')
        repaired = doc.is_repaired
        for pno, page in enumerate(doc):
            blocks = page.get_text('blocks')
            if not _pdf_page_is_text(blocks):
                continue
            for b_i, block in enumerate(blocks):
                txt = re.sub(r'\s+', ' ', block[4]).strip()
                if txt and block[6] == 0:
                    segs.append(Segment(segment_id=f'{path.name}#pg{pno}b{b_i}', file=path.name,
                                        loc=Loc(kind='pdf', page=pno, para=b_i), text=txt))
    graphic = not segs or _mostly_numbers(segs)
    if graphic and repaired:   # MuPDF «починил» битый/обрезанный файл и текста не нашёл — это не скан
        raise Unreadable('PDF повреждён или обрезан — текст не извлечь, не проверялся')
    return segs, graphic


def _mostly_numbers(segs) -> bool:
    txt = ' '.join(s.text for s in segs)
    letters = sum(ch.isalpha() for ch in txt)
    return letters < 0.3 * max(1, len(txt))


def ingest(paths: list[Path], work_dir: Path | None = None) -> tuple[list[Segment], list[FileStatus], dict[str, Path]]:
    """Возвращает сегменты, статусы файлов и карту «имя файла -> docx для рецензии»."""
    work_dir = Path(work_dir or tempfile.mkdtemp(prefix='reviser_'))
    work_dir.mkdir(parents=True, exist_ok=True)
    segs, statuses, review_src = [], [], {}
    for p in map(Path, paths):
        kind = p.suffix.lower()
        try:
            kind, kind_note = _kind(p, kind)
            if kind == '.docx':
                s = parse_docx(p)
                if s:
                    review_src[p.name] = p
                    statuses.append(FileStatus(name=p.name, status='parsed', segments=len(s), note=kind_note))
                else:
                    statuses.append(_no_text_status(p.name, p))
            elif kind in _VIA_OFFICE:
                conv, tool = convert_doc(p, work_dir), 'LibreOffice'
                if not conv:
                    conv, tool = convert_doc_msword(p, work_dir), 'MS Word'
                if conv:
                    s = parse_docx(conv, file_label=p.name)
                    if s:
                        review_src[p.name] = conv
                        statuses.append(FileStatus(name=p.name, status='converted', segments=len(s),
                                                   note=f'сконвертирован в .docx ({tool}); рецензия — в .docx'
                                                        + (f'; {kind_note}' if kind_note else '')))
                    else:
                        statuses.append(_no_text_status(p.name, conv))
                elif kind in ('.rtf', '.odt'):
                    raise Unreadable(f'нет LibreOffice (и MS Word) — {_KIND_RU[kind]} не прочитать')
                else:
                    s = parse_doc_text_fallback(p)
                    statuses.append(FileStatus(name=p.name, status='parsed', segments=len(s),
                                               note='LibreOffice не найден: текст через antiword, без координат таблиц и без рецензии Word'))
            elif kind == '.pdf':
                s, graphic = parse_pdf(p)
                if graphic:
                    statuses.append(FileStatus(name=p.name, status='skipped_graphic',
                                               note='графический PDF (чертёж/скан) — не проверялся'))
                    s = []
                else:
                    statuses.append(FileStatus(name=p.name, status='parsed', segments=len(s), note=kind_note))
            elif kind in ARCHIVES:
                statuses.append(FileStatus(name=p.name, status='failed',
                                           note=f'неподдерживаемый формат {kind}: архив — файлы из него распаковывает '
                                                'загрузка пакета или загрузчик ЕИС'))
                s = []
            else:
                statuses.append(FileStatus(name=p.name, status='failed', note=f'неподдерживаемый формат {kind}'))
                s = []
            for seg in s:
                seg.norm = normalize(seg.text)
            segs.extend(s)
        except Unreadable as exc:
            statuses.append(FileStatus(name=p.name, status='failed', note=str(exc)))
        except Exception as exc:  # noqa: BLE001 — один битый файл не валит пакет
            statuses.append(FileStatus(name=p.name, status='failed', note=_explain(exc, kind)))
    return segs, statuses, review_src
