"""Фича 13: битые перекрёстные ссылки внутри пакета.

Пакет повторяет структуру «Хеты»: основное ТЗ + приложения 1, 1.1 (план, графический PDF), 2 (котельная,
пункты автонумерацией Word), 2.2 (скан сертификата), 3 (ЛОС). Сам пакет «Хета» в git не лежит
(data/demo/), поэтому на нём — отдельный тест, который пропускается без папки.
"""
from pathlib import Path

import pytest
from docx import Document

from reviser.checkers.xrefs import _decimal_numbering, xref_findings
from reviser.contracts import FileStatus
from reviser.ingest import ingest

MAIN = 'Описание объекта закупки.docx'
A1 = 'Приложение 1 к ТЗ.docx'
A11 = 'Прил 1.1 План школы.pdf'
A2 = 'Приложение 2 котельная.docx'
A22 = 'Приложение №2.2 Уголь сертификат.pdf'
A3 = 'Приложение 3 к ТЗ ЛОС.docx'


def _doc(path: Path, paras: list[str], numbered: list[str] = (), table: list[list[str]] = ()):
    d = Document()
    for p in paras:
        d.add_paragraph(p)
    for p in numbered:                     # номер пункта — автонумерация Word, в тексте его нет
        d.add_paragraph(p, style='List Number')
    if table:
        t = d.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, v in enumerate(row):
                t.cell(r, c).text = v
    d.save(str(path))
    return path


@pytest.fixture(scope='module')
def package(tmp_path_factory):
    d = tmp_path_factory.mktemp('kheta')
    _doc(d / MAIN, [
        'ТЕХНИЧЕСКОЕ ЗАДАНИЕ',
        '1. Общие положения',
        '1.1 Объект: модульное здание школы в п. Хета, описание — в Приложении № 1 к ТЗ, план — в Приложении 1.1.',
        '1.2 Котельная — Приложение № 2, сертификат на уголь — Приложение № 2.2.',
        '2. Требования к работам',
        '2.1 Требования к ЛОС — см. Приложение № 4.',
        '2.2 Тепловая сеть — Приложение 2.1 к настоящему ТЗ.',
        '2.3 Гарантийный ремонт — согласно п. 2.2 и п. 2.5 настоящего ТЗ.',
        '2.4 Обоснование — п. 2 ч. 1 ст. 33 Закона № 44-ФЗ, вентиляция по п. 5.3 СП 60.13330.2020.',
        '2.5. Форма акта — Приложение № 1 к Контракту, штрафы — согласно разделу 9 контракта.',
        '3. Гарантия',
    ])
    _doc(d / A1, ['Приложение № 1 к Техническому заданию', 'Таблица 1'],
         table=[['№', 'Параметр', 'Требование'], ['1', 'Высота помещений', 'не менее 2,70 м'],
                ['4', 'Фундамент', 'силами Подрядчика'], ['5', 'Отделка', 'см. п. 4 и п. 7']])
    _doc(d / A2, ['Приложение № 2 к Техническому заданию', 'Котельная. Требования'],
         numbered=['Тепловая мощность 0,4 МВт.', 'Три котла по 0,1 МВт.', 'Топливо — уголь (Приложение № 2.2).',
                   'Гарантийный ремонт — 20 календарных дней.', 'Пусконаладка в соответствии с п. 4, отчёт по п. 9.',
                   'Требования к стокам — п. 6.3 Приложения № 3.'])
    _doc(d / A3, ['6. Гарантия', '6.1 Гарантийный срок — 24 месяца.',
                  '6.2 Восстановление работоспособности — 14 рабочих дней.', '7. Производительность',
                  '7.1 Производительность ЛОС 5,0 куб/сут.', '8. Нормативы', '8.5 СП 32.13330.2018',
                  '8.6 Согласно разделу 6 и п. 7.1; режим — см. п. 2.1 Технического задания, отчётность — п. 2.9 Технического задания.'])
    for name in (A11, A22):
        (d / name).write_bytes(b'')
    docx = [d / n for n in (MAIN, A1, A2, A3)]
    segs, statuses, review_src = ingest(docx, d / '_work')
    files = statuses + [FileStatus(name=n, status='skipped_graphic') for n in (A11, A22)]
    return xref_findings(segs, files, review_src), d


def _titles(fs):
    return sorted(f.title for f in fs)


def test_missing_attachments(package):
    fs, _ = package
    att = {f.title for f in fs if 'приложение' in f.title}
    assert att == {'Ссылка на приложение № 4: такого приложения в пакете нет',
                   'Ссылка на приложение № 2.1: такого приложения в пакете нет'}
    card = next(f for f in fs if '№ 4' in f.title)
    assert card.type == 'broken_xref' and card.severity == 'warning'
    assert card.evidence[0].file == MAIN and 'Приложение № 4' in card.evidence[0].quote
    # список того, что в пакете есть, — с файлами, включая графические PDF
    for n, name in (('1', A1), ('1.1', A11), ('2', A2), ('2.2', A22), ('3', A3)):
        assert f'№ {n} ({name})' in card.calculation


def test_missing_points(package):
    fs, _ = package
    pts = {f.title: f for f in fs if 'п.' in f.title}
    assert set(pts) == {
        f'Ссылка на п. 7: такого пункта в «{A1}» нет',
        f'Ссылка на п. 9: такого пункта в «{A2}» нет',
        f'Ссылка на п. 6.3: такого пункта в «{A3}» нет',
        f'Ссылка на п. 2.9: такого пункта в «{MAIN}» нет',
    }
    assert all(f.severity == 'review' for f in pts.values())
    assert 'В разделе 6 есть пункты: 6.1, 6.2' in pts[f'Ссылка на п. 6.3: такого пункта в «{A3}» нет'].calculation
    assert 'В разделе 2 есть пункты: 2.1, 2.2, 2.3, 2.4, 2.5' in \
        pts[f'Ссылка на п. 2.9: такого пункта в «{MAIN}» нет'].calculation


def test_no_false_positives(package):
    """Только 6 карточек выше. Не трогаем: существующие приложения 1, 1.1, 2, 2.2, 3; «к Контракту»;
    «п. 2 ч. 1 ст. 33»; «п. 5.3 СП 60.13330»; «разделу 9 контракта»; п. 4 при автонумерации Word;
    «п. 2.1 Технического задания» из приложения (пункт есть в основном ТЗ)."""
    fs, _ = package
    assert len(fs) == 6


def test_word_autonumbering(package):
    _, d = package
    assert _decimal_numbering(d / A2) == {'1', '2', '3', '4', '5', '6'}


def test_no_toc_no_findings():
    """Нет ни одного распознанного приложения — оглавления нет, ничего не утверждаем."""
    from reviser.contracts import Loc, Segment
    segs = [Segment(segment_id='s0', file='ТЗ.docx', loc=Loc(kind='para', para=0), text='См. Приложение № 4.')]
    assert xref_findings(segs, ['ТЗ.docx']) == []


DEMO = Path(__file__).resolve().parents[1] / 'data' / 'demo'


@pytest.mark.skipif(not DEMO.exists(), reason='пакет «Хета» (data/demo/) не в git')
def test_kheta_package():
    paths = sorted(p for p in DEMO.iterdir() if p.suffix.lower() in {'.docx', '.doc', '.pdf'})
    segs, statuses, review_src = ingest(paths)
    fs = xref_findings(segs, statuses, review_src)
    for f in fs:
        print(f.severity, f.title, '|', f.calculation, '|', [e.quote for e in f.evidence])
    att_numbers = {'1', '1.1', '2', '2.2', '3'}
    assert not [f for f in fs if f.severity == 'warning' and any(f'№ {n}:' in f.title for n in att_numbers)]
