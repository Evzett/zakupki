"""Неизмеримые формулировки (ZAKUP-68): ловим отсылки без документа, не трогаем конкретные ссылки."""
from reviser.checkers.vague import vague_findings
from reviser.contracts import Loc, Segment


def seg(i, text, file='ТЗ.docx'):
    return Segment(segment_id=f's{i}', file=file, loc=Loc(), text=text)


def types(segs):
    return {f.title for f in vague_findings(segs)}


def test_unnamed_standards_flagged_once_for_two_files():
    t = 'Здание должно быть изготовлено в соответствии со стандартами, показателями, утвержденными на данный вид Товара.'
    f = vague_findings([seg(1, t), seg(2, t.replace('со стандартами', 'с стандартами'), 'Прил 1.docx')])
    assert len(f) == 1 and len(f[0].evidence) == 2
    assert f[0].type == 'vague_requirement' and f[0].severity == 'review'
    assert 'в 2 файлах' in f[0].calculation


def test_concrete_norm_is_not_vague():
    assert not vague_findings([seg(1, 'Качество должно соответствовать действующим стандартам: ГОСТ 30735-2001.')])


def test_open_list_with_quoted_title():
    f = vague_findings([seg(1, '— ГОСТ 27751-2014 «Надежность строительных конструкций и оснований. Основные положения» и др.')])
    assert len(f) == 1 and 'и др.' in f[0].title


def test_contract_phrases_not_flagged():
    assert not vague_findings([seg(1, 'В случае выявления товара ненадлежащего качества Поставщик обязан произвести замену.'),
                               seg(2, 'Документы оформляются в соответствии с действующим законодательством Российской Федерации.')])


def test_other_docs():
    f = vague_findings([seg(1, 'И иным нормативным документам в соответствии с действующим законодательством.')])
    assert len(f) == 1 and 'иным нормативным' in f[0].title
