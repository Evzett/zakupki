"""Полное покрытие структурных и терминологических правил (reviser/checkers/structure.py)."""
import datetime as dt

from reviser.checkers.structure import structure_findings
from reviser.contracts import FileStatus, Loc, Segment


def seg(sid: str, text: str, file: str = 'ТЗ.docx', section: str = '') -> Segment:
    return Segment(segment_id=sid, file=file, section=section, loc=Loc(), text=text)


def test_empty_list_item_in_same_cell():
    segs = [
        seg('ТЗ.docx#t0r1c1p0', '10. СП 4.13130.2013 Системы противопожарной защиты'),
        seg('ТЗ.docx#t0r1c1p1', '11'),
    ]
    fs = structure_findings(segs)
    assert len(fs) == 1
    assert fs[0].type == 'missing_info' and 'Пустой пункт 11' in fs[0].title


def test_undefined_symbol():
    fs = structure_findings([seg('s1', 'С –')])
    assert len(fs) == 1
    assert fs[0].type == 'missing_info' and '«С»' in fs[0].title


def test_outdated_law_edition_only_if_older_than_prev_year():
    today = dt.date(2026, 12, 10)
    old = structure_findings([seg('s1', 'Водный кодекс РФ в редакции от 02.07.2021')], today=today)
    fresh = structure_findings([seg('s1', 'Водный кодекс РФ в редакции от 02.07.2025')], today=today)
    assert len(old) == 1 and old[0].type == 'norm_status' and '02.07.2021' in old[0].title
    assert fresh == []


def test_named_cancelled_rules_with_and_without_replacement_present():
    s_old = seg('s1', 'Правила устройства и безопасной эксплуатации паровых котлов.')
    fs_alone = structure_findings([s_old])
    assert len(fs_alone) == 1 and fs_alone[0].severity == 'error' and 'лишний' not in fs_alone[0].calculation

    s_new = seg('s2', 'Приказ Ростехнадзора от 15.12.2020 № 536.')
    fs_both = structure_findings([s_old, s_new])
    assert len(fs_both) == 1 and 'лишний' in fs_both[0].calculation


def test_sp_editions_newer_older_current_and_dedup():
    segs = [
        seg('s1', 'Применять СП 3.13130.2026 и СП 3.13130.2026 повторно.'),
        seg('s2', 'Также СП 131.13330.2012 и действующий СП 131.13330.2020.'),
        seg('s3', 'Неизвестный СП 999.13330.2025 не трогаем.'),
    ]
    fs = structure_findings(segs)
    titles = [f.title for f in fs]
    assert len(fs) == 2
    assert any('СП 3.13130.2026' in t and 'нет в нашем справочнике' in t for t in titles)
    assert any('СП 131.13330.2012' in t and '2020' in t for t in titles)


def test_supplier_vs_contractor_across_files():
    segs = [
        seg('a#1', 'Подрядчик обязуется выполнить монтаж.', 'ТЗ.docx'),
        seg('a#2', 'Подрядчик гарантирует качество.', 'ТЗ.docx'),
        seg('b#1', 'Поставщик поставляет котельную.', 'Котельная.docx'),
        seg('b#2', 'Поставщик передаёт паспорта.', 'Котельная.docx'),
        seg('b#3', 'Поставщик несёт ответственность.', 'Котельная.docx'),
    ]
    fs = structure_findings(segs)
    assert any(f.type == 'text_conflict' and 'Поставщик' in f.title and 'Подрядчик' in f.title for f in fs)


def test_contract_vs_agreement_across_files_ignores_subcontract():
    # Договор субподряда не считается расхождением
    ok = structure_findings([
        seg('a#1', 'По условиям контракта работы ведутся в срок.', 'ТЗ.docx'),
        seg('a#2', 'Срок действия контракта установлен.', 'ТЗ.docx'),
        seg('b#1', 'Допускается договор субподряда и договор страхования.', 'Прил1.docx'),
    ])
    assert not any('Контракт' in f.title for f in ok)

    bad = structure_findings([
        seg('a#1', 'По условиям контракта работы ведутся в срок.', 'ТЗ.docx'),
        seg('a#2', 'Срок действия контракта установлен.', 'ТЗ.docx'),
        seg('b#1', 'Работы выполняются в рамках настоящего договора.', 'Прил1.docx'),
    ])
    assert any(f.type == 'text_conflict' and 'Контракт' in f.title and 'Договор' in f.title for f in bad)


def test_missing_specification_ref():
    bad = structure_findings([
        seg('a#1', 'Поставка осуществляется согласно Спецификации.', 'ТЗ.docx'),
        seg('b#1', 'Общие требования к оборудованию.', 'Прил1.docx'),
    ])
    assert any(f.type == 'broken_xref' and 'Спецификац' in f.title for f in bad)

    # Если файл Спецификации есть — ошибки нет
    ok = structure_findings([
        seg('a#1', 'Поставка осуществляется согласно Спецификации.', 'ТЗ.docx'),
        seg('b#1', 'Перечень позиций.', 'Спецификация.docx'),
    ])
    assert not any(f.type == 'broken_xref' for f in ok)


    # Если файл Спецификации есть в job.files (например, .xlsx) — ошибки нет
    ok_xlsx = structure_findings(
        [seg('a#1', 'Поставка осуществляется согласно Спецификации.', 'ТЗ.docx'),
         seg('b#1', 'Общие требования.', 'Прил1.docx')],
        files=[FileStatus(name='Спецификация.xlsx', status='failed', note='неподдерживаемый формат')],
    )
    assert not any(f.type == 'broken_xref' for f in ok_xlsx)


def test_missing_warranty_duration_in_file():
    bad = structure_findings([
        seg('a#1', 'Подрядчик устраняет дефекты в течение срока действия гарантии.', 'ТЗ.docx'),
    ])
    assert any(f.type == 'missing_info' and 'Срок гарантии не указан' in f.title for f in bad)

    ok = structure_findings([
        seg('a#1', 'Гарантийный срок составляет 24 месяца с даты акта ПНР.', 'ТЗ.docx'),
        seg('a#2', 'Подрядчик устраняет дефекты в течение срока действия гарантии.', 'ТЗ.docx'),
    ])
    assert not any('Срок гарантии не указан' in f.title for f in ok)


def test_glove_sizes_closed_range_vs_gost():
    from reviser.checkers.structure import glove_sizes
    from reviser.contracts import Loc, Segment
    segs = [Segment(segment_id='d#1', file='Описание.docx', loc=Loc(), text='Перчатки смотровые латексные'),
            Segment(segment_id='d#2', file='Описание.docx', loc=Loc(), text='ХS (5,5-6)'),
            Segment(segment_id='d#3', file='Описание.docx', loc=Loc(), text='XL (9-9,5)'),
            Segment(segment_id='d#4', file='Описание.docx', loc=Loc(), text='M (7-7,5)')]
    fs = glove_sizes(segs)
    assert len(fs) == 1 and 'XS 5,5–6' in fs[0].title and 'XL 9–9,5' in fs[0].title and 'M ' not in fs[0].title
    assert glove_sizes(segs[1:]) == []          # не перчатки — правило молчит
