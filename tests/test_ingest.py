"""Разбор пакета кейса: статусы файлов, ключевые значения, нормализация.

Файлы кейса в репозиторий не кладём: тесты на них берут папку из REVISER_DEMO_DIR
(по умолчанию «пример Кейс 1» рядом с репозиторием) и пропускаются, если её нет.
"""
import os
from pathlib import Path

import pytest

from reviser.ingest import ingest
from reviser.normalize import normalize

CASE = Path(os.environ.get('REVISER_DEMO_DIR', Path(__file__).resolve().parents[2] / 'пример Кейс 1'))
needs_case = pytest.mark.skipif(not CASE.is_dir(), reason=f'нет папки кейса: {CASE}')


@pytest.fixture(scope='module')
def case(tmp_path_factory):
    files = sorted(p for p in CASE.iterdir() if p.suffix.lower() in ('.docx', '.doc', '.pdf'))
    segs, statuses, review_src = ingest(files, tmp_path_factory.mktemp('work'))
    return segs, {s.name: s for s in statuses}, review_src


def _status(statuses, part):
    return next(s for n, s in statuses.items() if part in n)


@needs_case
def test_graphic_pdfs_are_skipped_with_note(case):
    _, st, _ = case
    for part in ('План школы', 'Сертификат'):  # чертёж и скан
        s = _status(st, part)
        assert s.status == 'skipped_graphic' and s.note


@needs_case
def test_doc_converted_with_review_source(case):
    _, st, review_src = case
    s = _status(st, 'Котельная')
    assert s.status == 'converted' and s.segments > 30, s.note
    assert any('Котельная' in n for n in review_src)


@needs_case
@pytest.mark.parametrize('needle', ['5,0 м3/сут', '2,70 м', '20 календарных дней'])
def test_key_values_found_in_norm(case, needle):
    segs, _, _ = case
    assert any(needle in s.norm for s in segs)


@needs_case
def test_every_segment_has_norm(case):
    segs, _, _ = case
    assert all(s.norm for s in segs)


def test_tabs_and_breaks_become_spaces():
    from docx import Document
    from reviser.ingest import _text
    d = Document()
    p = d.add_paragraph('мощность')
    p.add_run().add_tab()
    p.add_run('0,1')
    p.add_run().add_break()
    p.add_run('МВт')
    assert _text(p._p) == 'мощность 0,1 МВт'


@pytest.mark.parametrize('raw, want', [
    ('в течение 20 (двадцати) календарных дней', 'в течение 20 календарных дней'),
    ('1 (одно) сооружение, 24 (двадцать четыре) месяца', '1 сооружение, 24 месяца'),
    ('насос 2 (шт.) и 30 (см. п. 2)', 'насос 2 (шт.) и 30 (см. п. 2)'),
    ('Eмкости из PСГБ', 'Емкости из РСГБ'),            # латинские E и P в русских словах
    ('ГОСТ ISO 9001, LED', 'ГОСТ ISO 9001, LED'),       # настоящая латиница остаётся
    ('5,0' + chr(0xA0) + 'м' + chr(0xB3) + '/сут ' + chr(0x2013) + chr(10) + 'не менее', '5,0 м3/сут - не менее'),
])
def test_normalize(raw, want):
    assert normalize(raw) == want
