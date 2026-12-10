"""Сводный отчёт DOCX + PDF по шаблону docxtpl (ZAKUP-23).

Шапка, сводка по типам и severity, таблица противоречий «цитата А | цитата Б | расчёт | рекомендация»,
таблица НПА «статус, замена, ссылка», блок «не удалось проверить»; PDF — LibreOffice из того же .docx.
"""
from __future__ import annotations

import pytest
from docx import Document

from reviser.contracts import Evidence, FileStatus, Finding, Fix, JobResult, Loc, NormRef, Segment
from reviser.ingest import find_soffice
from reviser.report import TEMPLATE, write_pdf, write_summary

A, B = 'Описание объекта закупки.docx', 'Приложение 2 к ТЗ Котельная.docx'


def _result() -> tuple[JobResult, list[Segment]]:
    segs = [Segment(segment_id='a#p3', file=A, loc=Loc(kind='para', para=3), text='3.2. Мощность котельной 2,5 МВт'),
            Segment(segment_id='b#p7', file=B, loc=Loc(kind='para', para=7), text='4.1. Мощность котельной 3 МВт'),
            Segment(segment_id='b#p9', file=B, loc=Loc(kind='para', para=9), text='Котлы по СП 89.13330.2012')]
    findings = [
        Finding(finding_id='F1', type='value_mismatch', severity='error', title='Мощность котельной: 2,5 МВт ≠ 3 МВт',
                evidence=[Evidence(segment_id='a#p3', file=A, quote='Мощность котельной 2,5 МВт'),
                          Evidence(segment_id='b#p7', file=B, quote='Мощность котельной 3 МВт <&>')],
                calculation='2,5 МВт ≠ 3 МВт', recommendation='Привести мощность к одному значению.',
                fixes=[Fix(file=A, segment_id='a#p3', old='2,5 МВт', new='3 МВт', verified=True)]),
        Finding(finding_id='F2', type='norm_status', severity='warning', title='СП 89.13330.2012: заменён',
                evidence=[Evidence(segment_id='b#p9', file=B, quote='Котлы по СП 89.13330.2012')],
                recommendation='Заменить на СП 89.13330.2016.'),
        Finding(finding_id='F3', type='vague_requirement', severity='review', title='Требование: «высокое качество»',
                evidence=[Evidence(segment_id='b#p9', file=B, quote='высокое качество')]),
    ]
    norms = [NormRef(code='СП 89.13330.2012', type='SP', mentions=['b#p9'], status='replaced',
                     replaced_by='СП 89.13330.2016', source_url='https://docs.cntd.ru/document/1200095526'),
             NormRef(code='ГОСТ 21563-2016', type='GOST', mentions=['a#p3'], status='active'),
             NormRef(code='ГОСТ 1-2030', type='GOST', status='not_found'),
             NormRef(code='СНиП II-35-76', type='SNIP', status='unchecked')]
    files = [FileStatus(name=A, status='parsed', segments=40), FileStatus(name=B, status='converted', segments=55),
             FileStatus(name='Приложение 2.2 Сертификат.pdf', status='skipped_graphic', note='0 стр. с текстом')]
    res = JobResult(job_id='j1', files=files, findings=findings, norms=norms,
                    stats={'seconds_total': 41.2, 'extract_fallback': {'reason': 'timeout', 'rule_requirements': 12,
                                                                       'segments': 95}})
    return res, segs


def _text(path) -> str:
    d = Document(str(path))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            parts.extend(c.text for c in row.cells)
    return '\n'.join(parts)


def test_template_is_shipped():
    assert TEMPLATE.exists(), 'шаблон собирается scripts/make_report_template.py'


def test_summary_sections(tmp_path):
    res, segs = _result()
    p = write_summary(res, tmp_path / 'report.docx', segs,
                      {'title': 'Котельная, пос. Хета', 'purchase_number': '0119300019824000123',
                       'customer': 'Администрация пос. Хета', 'checked_at': '2026-12-10T10:42:00'})
    text = _text(p)
    assert '{{' not in text and '{%' not in text, 'в отчёте остались теги шаблона'
    # шапка
    assert 'Котельная, пос. Хета' in text and '№ 0119300019824000123' in text and 'Администрация пос. Хета' in text
    assert '10.12.2026 10:42' in text
    assert 'Сертификат.pdf' in text and 'скан' in text
    # сводка: N ошибок по типам и severity
    assert 'Замечаний: 3' in text and 'Разные значения' in text and 'Итого' in text
    # противоречия: обе цитаты с местом, расчёт, рекомендация с готовой правкой
    assert '«Мощность котельной 2,5 МВт»' in text and '«Мощность котельной 3 МВт <&>»' in text
    assert 'п. 3.2' in text and 'п. 4.1' in text
    assert '2,5 МВт ≠ 3 МВт' in text and 'Привести мощность к одному значению.' in text
    # НПА: статус, замена, ссылка; отменённые и заменённые — первыми
    assert 'заменён' in text and 'заменить на СП 89.13330.2016' in text and 'действует' in text
    d = Document(str(p))
    urls = [r.target_ref for r in d.part.rels.values() if r.reltype.endswith('/hyperlink')]
    assert 'https://docs.cntd.ru/document/1200095526' in urls
    assert text.index('СП 89.13330.2012') < text.index('ГОСТ 21563-2016')
    # не удалось проверить
    assert 'Не удалось проверить' in text
    for s in ('сверьте вручную', 'СНиП II-35-76', 'ГОСТ 1-2030', 'извлечены правилами'):
        assert s in text, s


def test_summary_empty_package(tmp_path):
    p = write_summary(JobResult(job_id='j0', files=[FileStatus(name=A, status='parsed', segments=3)]),
                      tmp_path / 'r.docx')
    text = _text(p)
    assert 'Замечаний нет' in text and 'Ссылок на ГОСТ' in text and 'Всё прочитано и проверено' in text
    assert '{{' not in text and '{%' not in text


@pytest.mark.skipif(not find_soffice(), reason='нет LibreOffice')
def test_pdf_from_same_docx(tmp_path):
    res, segs = _result()
    docx = write_summary(res, tmp_path / 'report.docx', segs, {'title': 'Котельная'})
    pdf = write_pdf(docx)
    assert pdf == tmp_path / 'report.pdf' and pdf.read_bytes()[:5] == b'%PDF-'
    import pymupdf
    with pymupdf.open(pdf) as doc:
        text = ''.join(page.get_text() for page in doc)
    assert 'Отчёт о проверке документации закупки' in text and 'Мощность котельной' in text   # 3c21193: без «ИИ-ревизор»
    assert not list(tmp_path.glob('pdf_*')) and not list(tmp_path.glob('lo_*')), 'временные папки не убраны'
