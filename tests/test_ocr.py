"""Покрытие распознавания сканов (reviser/ocr.py) без сетевых вызовов."""
from types import SimpleNamespace
import zipfile

import fitz
import pytest

from reviser import config, ocr
from reviser.contracts import FileStatus


def _fake_client(reply_text='Пункт 1. Котельная.\n\nПункт 2. Гарантия 24 месяца.', cost=0.05, boom=False):
    class FakeCompletions:
        def create(self, **kwargs):
            if boom:
                raise RuntimeError('vision api down')
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=reply_text))],
                usage=SimpleNamespace(cost=cost),
            )
    return SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))


def _make_pdf(path):
    doc = fitz.open()
    page = doc.new_page(width=200, height=100)
    page.insert_text((10, 40), 'Scan')
    doc.save(path)
    doc.close()


def _make_image_docx(path, with_img=True):
    # Минимальный валидный PNG-заголовок
    png = b'\x89PNG\r\n\x1a\n' + b'\x00' * 32
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types/>')
        if with_img:
            z.writestr('word/media/image1.png', png)
            z.writestr('word/media/image2.jpg', b'\xff\xd8\xff\xe0' + b'\x00' * 16)


def test_available_flags(monkeypatch):
    monkeypatch.setattr(config, 'LLM_DISABLED', True)
    monkeypatch.setattr(config, 'LLM_API_KEY', 'k')
    assert not ocr.available()

    monkeypatch.setattr(config, 'LLM_DISABLED', False)
    assert ocr.available()

    monkeypatch.setattr(config, 'LLM_API_KEY', '')
    monkeypatch.setattr(config, 'LLM_BASE_URL', 'http://localhost:11434/v1')
    assert ocr.available()

    monkeypatch.setattr(config, 'LLM_BASE_URL', 'https://routerai.ru/api/v1')
    assert not ocr.available()


def test_blocks_splitting():
    assert ocr._blocks('  Строка 1\nпродолжение  \n\nаб\n\nВторой   блок  ') == [
        'Строка 1 продолжение', 'Второй блок'
    ]


def test_ocr_file_pdf_and_docx(tmp_path, monkeypatch):
    pdf = tmp_path / 'scan.pdf'
    _make_pdf(pdf)
    docx = tmp_path / 'scan.docx'
    _make_image_docx(docx, with_img=True)
    empty_docx = tmp_path / 'empty.docx'
    _make_image_docx(empty_docx, with_img=False)

    monkeypatch.setattr('reviser.extract.llm.make_client', lambda: _fake_client())
    usage = {}
    segs_pdf = ocr.ocr_file(pdf, model='vision-test', usage=usage)
    assert len(segs_pdf) == 2 and segs_pdf[0].segment_id == 'scan.pdf#ocr0b0'
    assert usage['cost'] == pytest.approx(0.05)

    segs_docx = ocr.ocr_file(docx, model='vision-test')
    assert len(segs_docx) == 4  # 2 картинки × 2 блока

    assert ocr.ocr_file(empty_docx, model='vision-test') == []


def test_ocr_scans_updates_statuses_and_handles_failure(tmp_path, monkeypatch):
    pdf_ok = tmp_path / 'ok.pdf'
    pdf_bad = tmp_path / 'bad.pdf'
    _make_pdf(pdf_ok)
    _make_pdf(pdf_bad)

    monkeypatch.setattr(config, 'LLM_DISABLED', True)
    segs, u = ocr.ocr_scans([pdf_ok], [FileStatus(name='ok.pdf', status='skipped_graphic')])
    assert segs == [] and u['files'] == 0

    monkeypatch.setattr(config, 'LLM_DISABLED', False)
    monkeypatch.setattr(config, 'LLM_API_KEY', 'key')

    def fake_ocr_file(p, model, usage):
        if p.name == 'bad.pdf':
            raise RuntimeError('timeout')
        usage['cost'] = usage.get('cost', 0.0) + 0.1
        return ocr._blocks('Текст со скана') and [
            ocr.Segment(segment_id='ok.pdf#ocr0b0', file='ok.pdf', loc=ocr.Loc(kind='pdf', page=0), text='Текст со скана')
        ]

    monkeypatch.setattr(ocr, 'ocr_file', fake_ocr_file)
    statuses = [
        FileStatus(name='ok.pdf', status='skipped_graphic', note='скан'),
        FileStatus(name='bad.pdf', status='skipped_graphic', note='скан'),
        FileStatus(name='already.docx', status='parsed', segments=5),
    ]
    segs, usage = ocr.ocr_scans([pdf_ok, pdf_bad], statuses)
    assert len(segs) == 1 and usage['files'] == 1 and usage['cost'] == pytest.approx(0.1)
    assert statuses[0].status == 'converted' and 'OCR' in statuses[0].note
    assert statuses[1].status == 'skipped_graphic' and 'распознать не удалось' in statuses[1].note
