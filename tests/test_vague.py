"""Неизмеримые формулировки (ZAKUP-68): ловим отсылки без документа, не трогаем конкретные ссылки."""
from reviser.checkers.vague import vague_findings
from reviser.contracts import Loc, NormRef, Segment
from reviser.texts import sources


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


def test_vague_suggests_concrete_norms_from_document():
    segs = [
        Segment(segment_id='ТЗ.docx#p1', file='ТЗ.docx', loc=Loc(),
                text='Оборудование должно соответствовать действующим стандартам.'),
        Segment(segment_id='ТЗ.docx#p2', file='ТЗ.docx', loc=Loc(),
                text='Котлы изготавливаются по ГОСТ 30735-2001 и СП 89.13330.2016.'),
    ]
    norms = [
        NormRef(code='ГОСТ 30735-2001', type='GOST', mentions=['ТЗ.docx#p2'], status='active',
                source_url='https://example.org/gost-30735'),
        NormRef(code='СП 53-101-98', type='SP', mentions=['ТЗ.docx#p2'], status='cancelled'),
    ]
    f = vague_findings(segs, norms=norms)
    assert len(f) == 1
    assert 'Варианты замены' in f[0].recommendation
    assert 'ГОСТ 30735-2001' in f[0].recommendation
    assert 'СП 53-101-98' not in f[0].recommendation

    srcs = sources(f[0], norms)
    assert srcs[0]['kind'] == 'norm' and srcs[0]['title'] == 'ГОСТ 30735-2001'
    fas = [s for s in srcs if s['kind'] == 'fas']
    assert fas and all(s.get('typical') is True for s in fas)


def test_open_list_has_autofix():
    s = Segment(segment_id='ТЗ.docx#p5', file='ТЗ.docx', loc=Loc(),
                text='— ГОСТ 27751-2014 «Надежность строительных конструкций» и др.')
    f = vague_findings([s])
    assert len(f) == 1 and len(f[0].fixes) == 1
    fix = f[0].fixes[0]
    assert fix.verified and fix.old in s.text
    assert 'и др.' not in fix.new and fix.new.endswith('.')
