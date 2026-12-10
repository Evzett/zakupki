"""Собрать шаблон сводного отчёта reviser/templates/report.docx (ZAKUP-23) для docxtpl.

Шаблон — обычный .docx с тегами Jinja: его можно открыть в Word и поправить оформление (шрифты, цвета,
ширину колонок), не трогая теги. Этот скрипт — исходная разметка: если правите шаблон руками в Word,
повторно его не запускайте, иначе правки затрутся.

    python scripts/make_report_template.py

Теги docxtpl: {{ x }} — текст, {{r x }} — RichText (цвет, ссылки, переносы строк),
{%tr for … %} — повтор строки таблицы, {%p if … %} — условный абзац (или таблица между двумя такими абзацами).
Что приходит в шаблон — reviser/report.py, summary_context().
"""
from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

OUT = Path(__file__).resolve().parents[1] / 'reviser' / 'templates' / 'report.docx'

# Айдентика продукта — те же цвета, что во frontend/src/index.css
INK = RGBColor(0x11, 0x13, 0x17)
PRIMARY = RGBColor(0x7B, 0x5C, 0xF0)
MUTED = RGBColor(0x80, 0x86, 0x8F)
LAVENDER = 'EEEAFE'
BORDER = 'E6E7EB'
FONT = 'Arial'          # в контейнере LibreOffice подставит метрически совместимый Liberation Sans


def _font(style, size: float, color: RGBColor = INK, bold: bool = False) -> None:
    style.font.name = FONT
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = color
    rpr = style.element.get_or_add_rPr()
    fonts = rpr.find(qn('w:rFonts'))
    if fonts is None:
        fonts = OxmlElement('w:rFonts')
        rpr.append(fonts)
    for a in ('w:ascii', 'w:hAnsi', 'w:cs', 'w:eastAsia'):
        fonts.set(qn(a), FONT)
    for a in ('w:asciiTheme', 'w:hAnsiTheme', 'w:cstheme', 'w:eastAsiaTheme'):
        fonts.attrib.pop(qn(a), None)


def _shade(cell, fill: str) -> None:
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), fill)
    tcpr.append(shd)


_TBLPR_ORDER = ('tblStyle', 'tblpPr', 'tblOverlap', 'bidiVisual', 'tblStyleRowBandSize', 'tblStyleColBandSize',
                'tblW', 'jc', 'tblCellSpacing', 'tblInd', 'tblBorders', 'shd', 'tblLayout', 'tblCellMar', 'tblLook')


def _put(tblpr, el) -> None:
    """Вставить в w:tblPr по порядку схемы: Word не открывает файл с элементами не на своих местах."""
    later = _TBLPR_ORDER[_TBLPR_ORDER.index(el.tag.split('}')[1]) + 1:]
    for child in tblpr:
        if child.tag.split('}')[1] in later:
            child.addprevious(el)
            return
    tblpr.append(el)


def _borders(table, color: str = BORDER, inside: bool = True) -> None:
    tblpr = table._tbl.tblPr
    b = OxmlElement('w:tblBorders')
    for side in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV'):
        e = OxmlElement(f'w:{side}')
        on = inside or side not in ('insideH', 'insideV')
        e.set(qn('w:val'), 'single' if on else 'nil')
        e.set(qn('w:sz'), '4')
        e.set(qn('w:space'), '0')
        e.set(qn('w:color'), color)
        b.append(e)
    _put(tblpr, b)


def _cell_margins(table, top=60, bottom=60, left=90, right=90) -> None:
    m = OxmlElement('w:tblCellMar')
    for side, v in (('top', top), ('left', left), ('bottom', bottom), ('right', right)):
        e = OxmlElement(f'w:{side}')
        e.set(qn('w:w'), str(v))
        e.set(qn('w:type'), 'dxa')
        m.append(e)
    _put(table._tbl.tblPr, m)


def _row_flag(row, tag: str) -> None:
    """w:tblHeader — повторять шапку на каждой странице, w:cantSplit — не рвать строку между страницами."""
    trpr = row._tr.get_or_add_trPr()
    h = OxmlElement(f'w:{tag}')
    h.set(qn('w:val'), 'true')
    trpr.append(h)


def _widths(table, widths: list[float]) -> None:
    # LibreOffice берёт ширину из w:tblGrid, Word — из w:tcW: задаём обе
    for col, w in zip(table.columns, widths):
        col.width = Cm(w)
    for row in table.rows:
        for c, w in zip(row.cells, widths):
            c.width = Cm(w)


def _set(cell, text: str, bold: bool = False, color: RGBColor | None = None, align=None) -> None:
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(0)
    if align is not None:
        p.alignment = align
    r = p.add_run(text)
    r.bold = bold
    if color is not None:
        r.font.color.rgb = color


def _table(doc, headers: list[str], widths: list[float], loop: str, cells: list[str],
           total: list[str] | None = None, center: tuple[int, ...] = ()):
    """Шапка + строка-цикл {%tr for %} + (необязательно) итоговая строка."""
    t = doc.add_table(rows=4 if total is None else 5, cols=len(headers))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    _borders(t)
    _cell_margins(t)
    for c, h in zip(t.rows[0].cells, headers):
        _set(c, h, bold=True)
        _shade(c, LAVENDER)
    _row_flag(t.rows[0], 'tblHeader')
    _set(t.rows[1].cells[0], f'{{%tr for {loop} %}}')
    for i, (c, v) in enumerate(zip(t.rows[2].cells, cells)):
        _set(c, v, align=WD_ALIGN_PARAGRAPH.CENTER if i in center else None)
    _row_flag(t.rows[2], 'cantSplit')
    _set(t.rows[3].cells[0], '{%tr endfor %}')
    if total is not None:
        for i, (c, v) in enumerate(zip(t.rows[4].cells, total)):
            _set(c, v, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER if i in center else None)
            _shade(c, 'F6F7F9')
    _widths(t, widths)
    return t


def _p(doc, text: str = '', style: str | None = None, color: RGBColor | None = None, size: float | None = None,
       bold: bool = False, after: float | None = None):
    p = doc.add_paragraph(style=style)
    if text:
        r = p.add_run(text)
        r.bold = bold
        if color is not None:
            r.font.color.rgb = color
        if size is not None:
            r.font.size = Pt(size)
    if after is not None:
        p.paragraph_format.space_after = Pt(after)
    return p


def build(out: Path = OUT) -> Path:
    doc = Document()
    sec = doc.sections[0]
    sec.orientation = WD_ORIENT.LANDSCAPE
    sec.page_width, sec.page_height = Cm(29.7), Cm(21.0)
    for side in ('left_margin', 'right_margin'):
        setattr(sec, side, Cm(1.6))
    sec.top_margin, sec.bottom_margin = Cm(1.4), Cm(1.4)

    st = doc.styles
    _font(st['Normal'], 9.5)
    st['Normal'].paragraph_format.space_after = Pt(3)
    st['Normal'].paragraph_format.line_spacing = 1.1
    _font(st['Title'], 22, PRIMARY, bold=True)
    st['Title'].paragraph_format.space_after = Pt(2)
    # у стиля Title в шаблоне python-docx нижняя рамка — убираем, айдентика без линеек
    ppr = st['Title'].element.get_or_add_pPr()
    for e in ppr.findall(qn('w:pBdr')):
        ppr.remove(e)
    _font(st['Heading 1'], 13, INK, bold=True)
    st['Heading 1'].paragraph_format.space_before = Pt(14)
    st['Heading 1'].paragraph_format.space_after = Pt(5)
    st['Heading 1'].paragraph_format.keep_with_next = True
    _font(st['List Bullet'], 9.5)

    # колонтитул: что за документ и номер страницы
    fp = sec.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = fp.add_run('ИИ-ревизор ТЗ · {{ title }} · стр. ')
    r.font.size, r.font.color.rgb = Pt(8), MUTED
    for kind, text in (('begin', None), (None, 'PAGE'), ('end', None)):
        run = fp.add_run()
        run.font.size, run.font.color.rgb = Pt(8), MUTED
        if kind:
            fc = OxmlElement('w:fldChar')
            fc.set(qn('w:fldCharType'), kind)
            run._r.append(fc)
        else:
            it = OxmlElement('w:instrText')
            it.set(qn('xml:space'), 'preserve')
            it.text = text
            run._r.append(it)

    # ---------- шапка ----------
    doc.add_paragraph('Отчёт ИИ-ревизора', style='Title')
    _p(doc, '{{ title }}', size=13, bold=True, after=8)
    kv = doc.add_table(rows=5, cols=2)
    kv.autofit = False
    _borders(kv, inside=False, color='FFFFFF')
    _cell_margins(kv, top=20, bottom=20, left=0, right=90)
    for row, (k, v) in zip(kv.rows, (('Закупка', '{{ purchase }}'), ('Заказчик', '{{ customer }}'),
                                     ('Проверено', '{{ checked }}'), ('Отчёт сформирован', '{{ date }}'),
                                     ('Что вошло', '{{ scope }}'))):
        _set(row.cells[0], k, color=MUTED)
        _set(row.cells[1], v)
    _widths(kv, [4, 22])

    doc.add_paragraph('Файлы пакета', style='Heading 1')
    _table(doc, ['Файл', 'Статус', 'Фрагментов', 'Примечание'], [11, 5.5, 2.5, 7.5],
           'f in files', ['{{ f.name }}', '{{r f.status }}', '{{ f.segments }}', '{{ f.note }}'], center=(2,))

    # ---------- сводка ----------
    doc.add_paragraph('Сводка', style='Heading 1')
    _p(doc, '{{r headline }}', after=6)
    doc.add_paragraph('{%p if by_type %}')
    _table(doc, ['Тип замечания', 'Ошибки', 'Предупреждения', 'На проверку', 'Всего'], [11.5, 3.5, 3.5, 3.5, 4.5],
           't in by_type', ['{{ t.name }}', '{{ t.error }}', '{{ t.warning }}', '{{ t.review }}', '{{ t.total }}'],
           total=['Итого', '{{ totals.error }}', '{{ totals.warning }}', '{{ totals.review }}', '{{ totals.total }}'],
           center=(1, 2, 3, 4))
    doc.add_paragraph('{%p endif %}')

    # ---------- противоречия ----------
    doc.add_paragraph('Противоречия и замечания', style='Heading 1')
    doc.add_paragraph('{%p if findings %}')
    _table(doc, ['№', 'Замечание', 'Цитата А', 'Цитата Б', 'Расчёт', 'Рекомендация'], [0.9, 5.2, 5.3, 5.3, 3.8, 6],
           'f in findings', ['{{ f.n }}', '{{r f.issue }}', '{{r f.quote_a }}', '{{r f.quote_b }}',
                             '{{ f.calculation }}', '{{r f.recommendation }}'], center=(0,))
    doc.add_paragraph('{%p endif %}')
    doc.add_paragraph('{%p if not findings %}')
    _p(doc, 'Замечаний нет: противоречий между файлами и устаревших ссылок не нашли.')
    doc.add_paragraph('{%p endif %}')

    # ---------- НПА ----------
    doc.add_paragraph('Нормативные документы', style='Heading 1')
    doc.add_paragraph('{%p if norms %}')
    _table(doc, ['Документ', 'Статус', 'Замена / что сделать', 'Где упоминается', 'Источник'], [5, 3, 6.5, 6.5, 5.5],
           'n in norms', ['{{ n.code }}', '{{r n.status }}', '{{ n.action }}', '{{ n.mentions }}', '{{r n.link }}'])
    doc.add_paragraph('{%p endif %}')
    doc.add_paragraph('{%p if not norms %}')
    _p(doc, 'Ссылок на ГОСТ, СП, СНиП и другие НПА в пакете не нашли.')
    doc.add_paragraph('{%p endif %}')

    # ---------- не удалось проверить ----------
    doc.add_paragraph('Не удалось проверить', style='Heading 1')
    doc.add_paragraph('{%p for x in unchecked %}')
    doc.add_paragraph('{{r x }}', style='List Bullet')
    doc.add_paragraph('{%p endfor %}')
    doc.add_paragraph('{%p if not unchecked %}')
    _p(doc, 'Всё прочитано и проверено: сканов без текста нет, статус каждого НПА известен.')
    doc.add_paragraph('{%p endif %}')

    _p(doc, 'Отчёт сформирован автоматически. Замечания — подсказка специалисту по закупкам: решение, '
            'исправлять ли документацию, принимает он.', color=MUTED, size=8).paragraph_format.space_before = Pt(14)

    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    return out


if __name__ == '__main__':
    print(build())
