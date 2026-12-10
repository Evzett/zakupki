"""Чистка замечаний: варианты исполнения, склейка повторов, арифметика не трогается (ZAKUP-125)."""
from reviser.checkers.dedup import clean_findings
from reviser.contracts import Evidence, Finding, Loc, Segment


def seg(sid, text, file='ТЗ.docx'):
    return Segment(segment_id=sid, file=file, loc=Loc(kind='para', para=0), text=text)


def ev(s):
    return Evidence(segment_id=s.segment_id, file=s.file, quote=s.text[:40])


def fnd(type_, title, segs, calc='', source='solver', severity='error'):
    return Finding(finding_id='', type=type_, severity=severity, title=title, evidence=[ev(s) for s in segs],
                   calculation=calc, source=source)


def test_variants_in_one_fragment_removed():
    s = seg('s1', 'Стела высотой 7 000 и 9 000 мм')
    out = clean_findings([fnd('value_mismatch', 'Расхождение: высота', [s, s], '7000 мм vs 9000 мм')], [s])
    assert out == []


def test_variant_word_removed():
    a, b = seg('a', 'Стела (вариант 1) высотой 9 000 мм'), seg('b', 'Стела (вариант 2) высотой 7 000 мм')
    stats = {}
    out = clean_findings([fnd('value_mismatch', 'Расхождение: высота', [a, b], '9000 мм vs 7000 мм')], [a, b], stats)
    assert out == [] and stats['cleanup']['variants'] == 1


def test_real_mismatch_kept():
    a, b = seg('a', 'Гарантийный срок 24 месяца'), seg('b', 'Гарантийный срок 60 месяцев', 'Контракт.docx')
    out = clean_findings([fnd('value_mismatch', 'Расхождение: гарантийный срок', [a, b], '24 мес vs 60 мес')], [a, b])
    assert len(out) == 1


def test_repeats_merged_into_one():
    """115 одинаковых замечаний по стелам на пакете ЕИС — одно замечание, места в evidence (не больше 8)."""
    segs = [seg(f's{i}', f'Высота опоры {i}: 7 000 мм', f'Лист{i}.docx') for i in range(20)]
    other = seg('x', 'Высота опоры по проекту 9 000 мм')
    items = [fnd('value_mismatch', 'Расхождение: высота опоры', [s, other], '7000 мм vs 9000 мм') for s in segs]
    stats = {}
    out = clean_findings(items, segs + [other], stats)
    assert len(out) == 1 and stats['cleanup']['merged'] == 19
    assert len(out[0].evidence) == 8


def test_different_params_not_merged():
    a, b, c = seg('a', 'Срок 10 дней'), seg('b', 'Срок 20 дней'), seg('c', 'Гарантия 1 год')
    items = [fnd('value_mismatch', 'Расхождение: срок поставки', [a, b], '10 дн vs 20 дн'),
             fnd('value_mismatch', 'Расхождение: гарантия', [c, b], '1 год vs 2 года')]
    assert len(clean_findings(items, [a, b, c])) == 2


def test_arithmetic_untouched():
    s = seg('s', 'Итого: 3 шт × 1 000 = 3 500 руб; варианты оплаты')
    out = clean_findings([fnd('arithmetic', 'Арифметика: итог', [s], '3 × 1000 = 3000 ≠ 3500')], [s])
    assert len(out) == 1


def test_not_checked_norm_removed():
    s = seg('s', 'по ГОСТ 1234')
    out = clean_findings([fnd('norm_value', 'ГОСТ 1234: не удалось сверить с нормой', [s], severity='review')], [s])
    assert out == []


def test_semantic_covered_by_exact_removed():
    a, b = seg('a', 'Гарантия 24 месяца'), seg('b', 'Гарантия 5 лет')
    exact = fnd('value_mismatch', 'Расхождение: гарантийный срок', [a, b], '24 мес vs 60 мес')
    llm = fnd('text_conflict', 'Гарантия по-разному', [a, b], source='llm_judge', severity='warning')
    stats = {}
    out = clean_findings([exact, llm], [a, b], stats)
    assert [f.source for f in out] == ['solver'] and stats['cleanup']['covered'] == 1


def test_semantic_items_never_merged_with_each_other():
    a, b = seg('a', 'Котельная'), seg('b', 'ЛОС: С –')
    items = [fnd('missing_info', 'Нет данных', [a], source='llm_judge', severity='review'),
             fnd('missing_info', 'Нет данных', [b], source='llm_judge', severity='review')]
    assert len(clean_findings(items, [a, b])) == 2


def test_sizes_are_variants():
    """Пакет ЕИС с перчатками: «вес размером XS ≥ 6 г, S ≥ 6,5 г» — разные размеры, не противоречие."""
    a, b = seg('a', 'Вес перчатки, 1 штука размером ХS Грамм >= 6'), seg('b', 'Вес перчатки, 1 штука размером L Грамм >= 7.5')
    out = clean_findings([fnd('threshold_mismatch', 'Разные пороги: вес', [a, b], '≥ 6 Грамм vs ≥ 7,5 Грамм')], [a, b])
    assert out == []


def test_distinct_cancelled_norms_and_sp_editions_not_merged():
    a = seg('a', 'Применять СП 53-101-98 и СП 3.13130.2026')
    b = seg('b', 'Применять СНиП 2.04.05-91 и СП 131.13330.2025')
    items = [
        fnd('norm_status', 'СП 53-101-98: отменён', [a], source='norm_checker'),
        fnd('norm_status', 'СНиП 2.04.05-91: отменён', [b], source='norm_checker'),
        fnd('norm_status', 'СП 3.13130.2026: такой редакции нет в нашем справочнике', [a], source='norm_checker', severity='review'),
        fnd('norm_status', 'СП 131.13330.2025: такой редакции нет в нашем справочнике', [b], source='norm_checker', severity='review'),
    ]
    out = clean_findings(items, [a, b])
    assert len(out) == 4


def test_llm_missing_info_on_different_topic_not_swallowed_by_rule():
    a, b = seg('a', '11'), seg('b', 'Требуется сертификат на уголь')
    rule = fnd('missing_info', 'Пустой пункт 11 в перечне', [a], source='rules', severity='review')
    llm = fnd('missing_info', 'Нет характеристик котлов и мощности котельной', [a, b], source='llm_judge', severity='review')
    out = clean_findings([rule, llm], [a, b])
    assert len(out) == 2


def test_semantic_repeat_same_place_dropped():
    """Модель дважды пишет про одно место разными словами — остаётся одно замечание."""
    from reviser.checkers.dedup import clean_findings
    from reviser.contracts import Evidence, Finding
    a = Finding(finding_id='', type='vague_requirement', severity='warning', title='Вес перчатки не по ГОСТ',
                evidence=[Evidence(segment_id='w', file='ТЗ.docx', quote='Вес 6 г')], source='llm_judge')
    b = a.model_copy(update={'title': 'Вес — проверка с порчей товара'})
    assert len(clean_findings([a, b], [], {})) == 1


def test_same_quotes_conflict_is_noise():
    """Перчатки, 11.12: «противоречие в длине» между «2 длина Миллиметр >= 230 и <= 260» и «>= 230 и <= 260»."""
    a, b = seg('a', '2 длина Миллиметр >= 230 и <= 260'), seg('b', '>= 230 и <= 260')
    f = fnd('text_conflict', 'Противоречие в длине', [a, b], source='llm_judge')
    f.evidence[0].quote, f.evidence[1].quote = a.text, b.text
    assert clean_findings([f], [a, b]) == []


def test_row_number_quotes_dropped():
    a, b = seg('a', '10'), seg('b', '11')
    f = fnd('missing_info', 'Пустые строки', [a, b], source='llm_judge', severity='review')
    f.evidence[0].quote, f.evidence[1].quote = '10', '11'
    assert clean_findings([f], [a, b]) == []


def test_repeat_from_other_file_dropped():
    a = seg('a', 'Вес перчатки, 1 штука размером ХS Грамм >= 6')
    b = seg('b', 'Вес перчатки, 1 штука размером ХS')
    f = fnd('vague_requirement', 'Вес не по ГОСТ', [a], source='llm_judge')
    g = fnd('vague_requirement', 'Вес не предусмотрен ГОСТ', [b], source='llm_judge')
    f.evidence[0].quote, g.evidence[0].quote = a.text, b.text
    assert len(clean_findings([f, g], [a, b])) == 1


def test_gisp_notices_are_different_positions():
    """Уведомление ГИСП на позицию 1 (≥ 0,18 мм) и на позицию 2 (0,11–0,16 мм) — разные товары."""
    head = 'Документ сформирован автоматически системой ГИСП Уведомление об отсутствии товара'
    h1, h2 = seg('h1', head, '22.pdf'), seg('h2', head, '23.pdf')
    a, b = seg('a', 'толщина >= 0.18', '22.pdf'), seg('b', 'толщина >= 0.11 и <= 0.16', '23.pdf')
    f = fnd('text_conflict', 'Противоречие в толщине', [a, b], source='llm_judge')
    assert clean_findings([f], [h1, h2, a, b]) == []
