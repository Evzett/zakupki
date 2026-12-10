"""Синтетический «грязный» корпус ЕИС для тестов разбора (ZAKUP-88). Файлы заказчика не используются.

build(dst) создаёт файлы и возвращает список случаев: имя файла, что это за случай, ожидаемый статус ingest
и ожидаемая категория отчёта покрытия (scripts/eis_coverage.py). Инструменты, которых нет на машине
(LibreOffice для .doc), дают случай с ``skip`` — тест его пропускает, отчёт пишет причину.
"""
from __future__ import annotations

import io
import shutil
import struct
import subprocess
import tempfile
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

TZ_LINES = [
    'ТЕХНИЧЕСКОЕ ЗАДАНИЕ',
    '1. Требования к поставляемому товару:',
    'Насос центробежный, производительность не менее 5,0 м3/ч, напор не менее 20 м.',
    'Срок поставки товара — не более 20 (двадцати) календарных дней с даты заключения контракта.',
    'Гарантийный срок на товар — не менее 24 месяцев с даты подписания документа о приёмке.',
    'Мощность электродвигателя должна быть не более 1,5 кВт, напряжение питания 380 В.',
    'Товар должен соответствовать требованиям ГОСТ 31839-2012 и ГОСТ Р 52743-2007.',
]
# в PDF гарантийный срок другой — конвейер должен найти противоречие между двумя исправными файлами пакета
PDF_LINES = [ln.replace('не менее 24 месяцев', 'не менее 12 месяцев') for ln in TZ_LINES]


@dataclass
class Case:
    name: str           # имя файла в корпусе (у архивов — сам архив)
    what: str           # негативный случай словами, для отчёта
    status: str         # ожидаемый статус ingest: parsed / converted / skipped_graphic / failed / archive
    category: str       # ожидаемая категория покрытия: разобран / скан / ошибка / неподдерживаемый / архив
    note: str = ''      # подстрока, которая должна быть в примечании (понятная причина)
    skip: str = ''      # почему случай не собран на этой машине


def _docx_bytes(lines=TZ_LINES, table=True) -> bytes:
    from docx import Document
    d = Document()
    for ln in lines:
        d.add_paragraph(ln)
    if table:
        t = d.add_table(rows=2, cols=2)
        t.style = 'Table Grid'
        t.cell(0, 0).text, t.cell(0, 1).text = 'Производительность', 'не менее 5,0 м3/ч'
        t.cell(1, 0).text, t.cell(1, 1).text = 'Напор', 'не менее 20 м'
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _pdf_doc_with_text(lines=PDF_LINES):
    import pymupdf
    doc = pymupdf.open()
    page = doc.new_page()
    font = pymupdf.Font('helv') if not _cyr_font() else pymupdf.Font(fontfile=_cyr_font())
    tw = pymupdf.TextWriter(page.rect)
    y = 60
    for ln in lines * 2:                       # страница с достаточным объёмом текста (>200 знаков)
        for part in [ln[i:i + 80] for i in range(0, len(ln), 80)]:
            tw.append((40, y), part, font=font, fontsize=10)
            y += 14
    tw.write_text(page)
    return doc


def _cyr_font() -> str | None:
    for p in ('/usr/share/fonts/TTF/DejaVuSans.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
              '/usr/share/fonts/dejavu/DejaVuSans.ttf', '/usr/share/fonts/liberation/LiberationSans-Regular.ttf',
              '/usr/share/fonts/TTF/LiberationSans-Regular.ttf', 'C:/Windows/Fonts/arial.ttf'):
        if Path(p).exists():
            return p
    return None


def _pdf_bytes(**enc) -> bytes:
    doc = _pdf_doc_with_text()
    out = doc.tobytes(garbage=0, **enc)
    doc.close()
    return out


def _scan_pdf_bytes() -> bytes:
    """Скан: страница-картинка без текстового слоя."""
    import pymupdf
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 300, 400), False)
    pix.set_rect(pix.irect, (235, 235, 235))
    pix.set_rect(pymupdf.IRect(30, 40, 270, 60), (20, 20, 20))      # «строки текста» — только пиксели
    pix.set_rect(pymupdf.IRect(30, 80, 250, 95), (20, 20, 20))
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=pix.tobytes('png'))
    out = doc.tobytes()
    doc.close()
    return out


def _scan_docx_bytes() -> bytes:
    """DOCX, в который вставлены только картинки-сканы — текста нет."""
    import pymupdf
    from docx import Document
    from docx.shared import Cm
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 260), False)
    pix.set_rect(pix.irect, (240, 240, 240))
    d = Document()
    d.add_picture(io.BytesIO(pix.tobytes('png')), width=Cm(10))
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _unrar() -> bool:
    from reviser.eis.download import can_unpack
    return can_unpack('.rar')                    # 7z без кодека RAR (p7zip в Fedora) не считается


def _conv() -> bool:
    from reviser.ingest import have_converter
    return have_converter()


def _rtf_cp1251(text: str) -> bytes:
    body = ''.join(f"\\'{b:02x}" if b > 127 else chr(b) for b in text.encode('cp1251'))
    body = body.replace('\n', '\\par\n')
    return ('{\\rtf1\\ansi\\ansicpg1251\\deff0{\\fonttbl{\\f0\\fswiss\\fcharset204 Arial;}}\\f0\\fs20\n'
            + body + '\\par\n}').encode('ascii')


def _soffice_doc(docx: bytes, work: Path) -> bytes | None:
    soffice = shutil.which('soffice') or shutil.which('libreoffice')
    if not soffice:
        return None
    src = work / 'src.docx'
    src.write_bytes(docx)
    try:
        subprocess.run([soffice, '--headless', f'-env:UserInstallation=file://{work}/lo', '--convert-to', 'doc',
                        '--outdir', str(work), str(src)], check=True, capture_output=True, timeout=180)
    except (OSError, subprocess.SubprocessError):
        return None
    out = work / 'src.doc'
    return out.read_bytes() if out.exists() else None


class _Cp866Info(zipfile.ZipInfo):
    """Имя пишется байтами cp866 без флага UTF-8 — как у архиваторов Windows и в архивах ЕИС."""
    def _encodeFilenameFlags(self):
        return self.filename.encode('cp437'), self.flag_bits & ~0x800


def _zip(entries: list[tuple[str, bytes]], utf8_names: bool = True) -> bytes:
    """ZIP; utf8_names=False — имена в cp866 без флага UTF-8."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            if utf8_names:
                z.writestr(name, data)
            else:
                info = _Cp866Info(name.encode('cp866').decode('cp437'))
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, data)
    return buf.getvalue()


def rar4_stored(name: str, data: bytes) -> bytes:
    """Минимальный RAR 4.x без сжатия (метод «store»): rar на машине не нужен, читается unrar/bsdtar/7z."""
    def block(htype: int, flags: int, body: bytes) -> bytes:
        head = struct.pack('<BHH', htype, flags, 7 + len(body)) + body
        return struct.pack('<H', zlib.crc32(head) & 0xFFFF) + head
    fname = name.encode('ascii')   # только ASCII-имена: Unicode-имена в RAR 4 кодируются отдельно
    file_body = struct.pack('<IIBIIBBHI', len(data), len(data), 2, zlib.crc32(data) & 0xFFFFFFFF,
                            0x5B210000, 20, 0x30, len(fname), 0x20) + fname
    return (b'Rar!\x1a\x07\x00' + block(0x73, 0, b'\x00' * 6) + block(0x74, 0x8000, file_body) + data
            + block(0x7B, 0x4000, b''))


def build(dst: Path) -> list[Case]:
    dst = Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    docx, pdf = _docx_bytes(), _pdf_bytes()
    cases: list[Case] = []

    def put(name: str, data: bytes, *args, **kw) -> None:
        (dst / name).write_bytes(data)
        cases.append(Case(name, *args, **kw))

    put('01_ТЗ_нормальное.docx', docx, 'нормальный DOCX (контроль)', 'parsed', 'разобран')
    put('02_ТЗ_текстовый.pdf', pdf, 'текстовый PDF (контроль)', 'parsed', 'разобран')
    put('03_пустой.docx', b'', 'пустой файл 0 байт (.docx)', 'failed', 'ошибка', 'пустой')
    put('04_пустой.pdf', b'', 'пустой файл 0 байт (.pdf)', 'failed', 'ошибка', 'пустой')
    put('05_обрезанный.docx', docx[:len(docx) // 2], 'обрезанный DOCX (обрыв при копировании)', 'failed', 'ошибка',
        'повреждён')
    put('06_обрезанный.pdf', pdf[:len(pdf) // 3], 'обрезанный PDF', 'failed', 'ошибка', 'повреждён')
    import pymupdf
    put('07_с_паролем.pdf', _pdf_bytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw='own', user_pw='secret'),
        'PDF, защищённый паролем на открытие', 'failed', 'ошибка', 'паролем')
    put('08_скан.pdf', _scan_pdf_bytes(), 'скан без текстового слоя (PDF)', 'skipped_graphic', 'скан', 'скан')
    put('09_скан_в_ворде.docx', _scan_docx_bytes(), 'DOCX из одних картинок-сканов', 'skipped_graphic', 'скан', 'скан')
    put('10_pdf_под_видом.docx', pdf, 'неверное расширение: внутри PDF, имя .docx', 'parsed', 'разобран', 'внутри PDF')
    put('11_мусор.pdf', b'\x00\x01not a pdf at all' * 50, 'мусор с расширением .pdf', 'failed', 'ошибка', 'повреждён')
    text_1251 = '\n'.join(TZ_LINES)
    put('12_cp1251.rtf', _rtf_cp1251(text_1251), 'RTF в cp1251 (\\ansicpg1251)',
        'converted' if _conv() else 'failed',
        'разобран' if _conv() else 'ошибка')
    put('13_cp1251.txt', text_1251.encode('cp1251'), 'TXT в cp1251', 'failed', 'неподдерживаемый', 'неподдерживаемый')
    put('14_cp1251.csv', ('Параметр;Значение\n' + 'Напор;не менее 20 м\n').encode('cp1251'), 'CSV в cp1251',
        'failed', 'неподдерживаемый', 'неподдерживаемый')

    with tempfile.TemporaryDirectory(prefix='dirty_doc_') as w:
        doc = _soffice_doc(docx, Path(w))
    if doc:
        put('15_старый.doc', doc, 'старый .doc (Word 97-2003)', 'converted', 'разобран')
        put('16_обрезанный.doc', doc[:len(doc) // 2], 'обрезанный .doc', 'failed', 'ошибка')
        # свой текст, иначе байты совпадут с 12_cp1251.rtf (тот же _rtf_cp1251(text_1251)) и загрузчик ЕИС
        # пометит файл дубликатом по SHA-256 — в проверку он не попадёт
        put('17_rtf_под_видом.doc', _rtf_cp1251(text_1251 + '\nRTF под видом .doc.'),
            '.doc, внутри RTF в cp1251 (частое в ЕИС)', 'converted', 'разобран')
    else:
        for n, w_ in (('15_старый.doc', 'старый .doc'), ('16_обрезанный.doc', 'обрезанный .doc'),
                      ('17_rtf_под_видом.doc', '.doc, внутри RTF')):
            cases.append(Case(n, w_, 'converted', 'разобран', skip='нет LibreOffice: .doc не собрать'))

    # архивы (у ТЗ внутри свой текст, иначе загрузчик ЕИС пометит их дубликатами по SHA-256): разбираются загрузчиком ЕИС (reviser/eis/download.py: unpack) и при загрузке пакета (packages.accept_files)
    put('20_архив_cp866.zip', _zip([('ТЗ_насос.docx', _docx_bytes(TZ_LINES + ['Из архива cp866.'])), ('Скан_сертификата.pdf', _scan_pdf_bytes())],
                                   utf8_names=False),
        'ZIP с именами в cp866 (без флага UTF-8)', 'archive', 'архив')
    put('21_архив_в_архиве.zip', _zip([('внутренний.zip', _zip([('ТЗ_вложенное.docx', _docx_bytes(TZ_LINES + ['Из вложенного архива.']))])),
                                       ('Описание.pdf', pdf)]),
        'архив внутри архива', 'archive', 'архив')
    put('22_архив.rar', rar4_stored('TZ_rar.docx', _docx_bytes(TZ_LINES + ['Из архива RAR.'])), 'RAR (RAR 4, без сжатия)', 'archive',
        'архив' if _unrar() else 'ошибка')   # без 7-Zip с RAR / unrar / bsdtar RAR не открыть — это честная «ошибка»
    put('23_битый.zip', b'PK\x03\x04' + b'\x00' * 40, 'битый ZIP', 'archive', 'ошибка', 'повреждён')
    return cases
