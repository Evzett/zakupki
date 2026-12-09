"""Фича 19: правка на правилах, перепроверка солвером и исправление Word (track changes)."""
from docx import Document

from reviser.contracts import Loc, Segment
from reviser.extract.rules import extract_rules
from reviser.checkers.solver import check
from reviser.fix import apply_tracked_change, propose_fixes

A = 'Гарантийный ремонт оборудования производится в течение 20 (двадцати) календарных дней с момента уведомления.'
B = 'Гарантийный ремонт оборудования производится в течение 14 (четырнадцати) рабочих дней с момента уведомления.'


def segs(a=A, b=B):
    return [Segment(segment_id='s0', file='Котельная.docx', section='Гарантия', loc=Loc(kind='para', para=0), text=a),
            Segment(segment_id='s1', file='ЛОС.docx', section='Гарантия', loc=Loc(kind='para', para=0), text=b)]


def test_rules_fix_removes_unit_mismatch():
    ss = segs()
    reqs = extract_rules(ss)
    fs = check(reqs, ss)
    assert [f.type for f in fs] == ['unit_mismatch']
    stats = propose_fixes(fs, reqs, ss, use_llm=False)
    fx = fs[0].fixes
    assert stats['verified'] == 1 and len(fx) == 1 and fx[0].verified, fx
    assert fx[0].segment_id == 's1' and '14' in fx[0].old and fx[0].new.startswith('20')


def test_group_of_three_terms_fixed_together():
    """Три связанных срока: правка одной пары создала бы новое противоречие — правим группой."""
    c = 'Гарантийный ремонт оборудования производится в течение 30 (тридцати) календарных дней с момента уведомления.'
    ss = segs() + [Segment(segment_id='s2', file='Описание объекта закупки.docx', section='Гарантия',
                           loc=Loc(kind='para', para=0), text=c)]
    reqs = extract_rules(ss)
    fs = check(reqs, ss)
    assert len(fs) >= 2
    stats = propose_fixes(fs, reqs, ss, use_llm=False)
    assert stats['groups'] == 1 and stats['verified'] == 1
    fixed = {x.segment_id: x.new for f in fs for x in f.fixes}
    assert set(fixed) == {'s0', 's1'} and all(v.startswith('30') for v in fixed.values())   # к основному описанию


def test_unverified_when_fix_does_not_help():
    ss = segs()
    reqs = extract_rules(ss)
    fs = check(reqs, ss)
    from reviser.contracts import Fix
    from reviser.fix import verify
    bad = [Fix(file='ЛОС.docx', segment_id='s1', old='с момента', new='после', source='llm')]
    verify(bad, fs, reqs, ss, extract_rules)
    assert not bad[0].verified


def test_tracked_change_across_runs(tmp_path):
    doc = Document()
    p = doc.add_paragraph()
    p.add_run('в течение 14 (четыр')
    p.add_run('надцати) рабочих дней')
    assert apply_tracked_change(p, '14 (четырнадцати) рабочих дней', '20 календарных дней')
    path = tmp_path / 'x.docx'
    doc.save(path)
    xml = Document(path).paragraphs[0]._p.xml
    assert '<w:del ' in xml and '<w:ins ' in xml
    assert 'четыр</w:delText>' in xml and '20 календарных дней</w:t>' in xml
    assert Document(path).paragraphs[0].text == 'в течение '      # видимый текст без исправлений: del/ins вне w:r абзаца


def test_tracked_change_missing_text():
    p = Document().add_paragraph('нет такого')
    assert not apply_tracked_change(p, '14 дней', '20 дней')
