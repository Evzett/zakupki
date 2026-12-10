"""Смысловой проход без сети: клиент подменён, ответы модели заданы в тесте (ZAKUP-125)."""
import json
from types import SimpleNamespace

import pytest

from reviser import config
from reviser.checkers import semantic
from reviser.contracts import Loc, Segment


def seg(sid, file, text, section=''):
    return Segment(segment_id=sid, file=file, section=section, loc=Loc(kind='para', para=0), text=text)


SEGS = [
    seg('a1', 'ТЗ.docx', 'Гарантийный срок на выполненные работы составляет 24 месяца с даты подписания акта.'),
    seg('b1', 'Контракт.docx', 'Гарантийный срок на результат работ — 5 лет с даты приемки.'),
    seg('c1', 'ТЗ.docx', 'Котельная: поставка и монтаж оборудования котельной.'),
]


class FakeClient:
    """Отвечает по виду запроса: поиск — `issues[kind]`, самопроверка — `verdict(title)`."""

    def __init__(self, issues=None, verdict=None, fail=None):
        self.issues, self.verdict, self.fail = issues or {}, verdict or (lambda t: True), fail or {}
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kw):
        system, user = kw['messages'][0]['content'], kw['messages'][1]['content']
        if system == semantic.VERIFY_SYSTEM:
            title = user.splitlines()[0].removeprefix('Замечание: ')
            self.calls.append(('verify', title))
            body = {'defect': self.verdict(title), 'reason': 'тест'}
        else:
            kind = next(k for k, v in semantic.FOCUS.items() if user.endswith(v))
            self.calls.append(('find', kind))
            if self.fail.get(kind, 0) > 0:
                self.fail[kind] -= 1
                raise TimeoutError('тестовый таймаут')
            body = {'issues': self.issues.get(kind, [])}
        msg = SimpleNamespace(content=json.dumps(body, ensure_ascii=False))
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)], usage=None)


GUARANTEE = {'kind': 'conflict', 'title': 'Гарантийный срок различается', 'explanation': '24 мес и 5 лет',
             'quotes': [{'id': 'a1', 'quote': 'составляет 24 месяца'}, {'id': 'b1', 'quote': 'результат работ — 5 лет'}]}
FAKE = {'kind': 'missing', 'title': 'Нет мощности котельной', 'explanation': 'выдумано',
        'quotes': [{'id': 'c1', 'quote': 'мощность котельной 2 МВт'}]}     # такой фразы в тексте нет
BOILER = {'kind': 'missing', 'title': 'Нет характеристик котельной', 'explanation': 'мощность, котлы, топливо',
          'quotes': [{'id': 'c1', 'quote': 'поставка и монтаж оборудования котельной'}]}


@pytest.fixture(autouse=True)
def _cfg(monkeypatch):
    monkeypatch.setattr(config, 'SEMANTIC_ENABLED', True)
    monkeypatch.setattr(config, 'LLM_DISABLED', False)
    monkeypatch.setattr(config, 'SEMANTIC_MODEL', '')
    monkeypatch.setattr(config, 'SEMANTIC_RUNS', 1)
    monkeypatch.setattr(config, 'SEMANTIC_RETRIES', 1)
    monkeypatch.setattr(config, 'SEMANTIC_VERIFY', False)
    monkeypatch.setattr(semantic.time, 'sleep', lambda s: None)


def test_invented_quote_dropped():
    stats = {}
    out = semantic.semantic_findings(SEGS, model='m', stats=stats, client=FakeClient({'missing': [FAKE, BOILER]}))
    assert [f.title for f in out] == ['Нет характеристик котельной']
    assert stats['semantic']['dropped_unverified'] == 1
    assert out[0].evidence[0].segment_id == 'c1' and out[0].source == 'llm_judge'


def test_conflict_needs_two_places():
    one_side = {**GUARANTEE, 'quotes': GUARANTEE['quotes'][:1]}
    out = semantic.semantic_findings(SEGS, model='m', client=FakeClient({'conflict': [one_side]}))
    assert out == []


def test_found_quote_in_other_segment_if_id_wrong():
    wrong_id = {**GUARANTEE, 'quotes': [{'id': 'c1', 'quote': 'составляет 24 месяца'}, GUARANTEE['quotes'][1]]}
    out = semantic.semantic_findings(SEGS, model='m', client=FakeClient({'conflict': [wrong_id]}))
    assert [e.segment_id for e in out[0].evidence] == ['a1', 'b1']


def test_timeout_retried(monkeypatch):
    stats = {}
    client = FakeClient({'conflict': [GUARANTEE]}, fail={'conflict': 1})
    out = semantic.semantic_findings(SEGS, model='m', stats=stats, client=client)
    assert len(out) == 1 and stats['semantic']['failed_calls'] == 0
    assert client.calls.count(('find', 'conflict')) == 2


def test_failure_after_retries_does_not_break():
    stats = {}
    client = FakeClient({'conflict': [GUARANTEE], 'missing': [BOILER]}, fail={'conflict': 5})
    out = semantic.semantic_findings(SEGS, model='m', stats=stats, client=client)
    assert [f.title for f in out] == ['Нет характеристик котельной']
    assert stats['semantic']['failed_calls'] == 1


def test_runs_united_and_votes(monkeypatch):
    monkeypatch.setattr(config, 'SEMANTIC_RUNS', 2)
    stats = {}
    out = semantic.semantic_findings(SEGS, model='m', stats=stats,
                                     client=FakeClient({'conflict': [GUARANTEE], 'missing': [BOILER]}))
    assert len(out) == 2                                   # одно и то же в двух прогонах — не задваивается
    assert stats['semantic']['votes'] == [2, 2] and stats['semantic']['per_run'] == [2, 2]


def test_self_check_rejects(monkeypatch):
    monkeypatch.setattr(config, 'SEMANTIC_VERIFY', True)
    stats = {}
    client = FakeClient({'conflict': [GUARANTEE], 'missing': [BOILER]}, verdict=lambda t: 'Гарантийный' in t)
    out = semantic.semantic_findings(SEGS, model='m', stats=stats, client=client)
    assert [f.title for f in out] == ['Гарантийный срок различается']
    assert stats['semantic']['rejected_by_check'] == ['Нет характеристик котельной']


def test_self_check_failure_keeps_finding(monkeypatch):
    monkeypatch.setattr(config, 'SEMANTIC_VERIFY', True)

    def boom(title):
        raise TimeoutError
    out = semantic.semantic_findings(SEGS, model='m', client=FakeClient({'missing': [BOILER]}, verdict=boom))
    assert len(out) == 1


def test_semantic_model_setting(monkeypatch):
    monkeypatch.setattr(config, 'SEMANTIC_MODEL', 'deepseek/deepseek-v4-flash')
    stats = {}
    semantic.semantic_findings(SEGS, model='gemma4:26b', stats=stats, client=FakeClient())
    assert stats['semantic']['model'] == 'deepseek/deepseek-v4-flash'


def test_disabled_without_llm(monkeypatch):
    monkeypatch.setattr(config, 'LLM_DISABLED', True)
    assert semantic.semantic_findings(SEGS, model='m', client=FakeClient({'conflict': [GUARANTEE]})) == []


def test_ciphered_norm_with_year_left_to_norm_checker():
    segs = SEGS + [seg('n1', 'ТЗ.docx', '8. СП 41-101-95 «Проектирование тепловых пунктов»;'),
                   seg('n2', 'ТЗ.docx', '10. СП 4.13130 "Системы противопожарной защиты"'),
                   seg('n3', 'ТЗ.docx', '2. Правила устройства и безопасной эксплуатации паровых котлов')]
    issues = {'outdated': [
        {'kind': 'outdated', 'title': 'Устаревший СП 41-101-95', 'quotes': [{'id': 'n1', 'quote': 'СП 41-101-95 «Проектирование'}]},
        {'kind': 'outdated', 'title': 'СП 4.13130 без года', 'quotes': [{'id': 'n2', 'quote': 'СП 4.13130 "Системы'}]},
        {'kind': 'outdated', 'title': 'Старые правила по котлам', 'quotes': [{'id': 'n3', 'quote': 'Правила устройства и безопасной'}]}]}
    stats = {}
    out = semantic.semantic_findings(segs, model='m', stats=stats, client=FakeClient(issues))
    assert [f.title for f in out] == ['СП 4.13130 без года', 'Старые правила по котлам']
    assert stats['semantic']['dropped_ciphered_norms'] == 1


def test_same_problem_in_other_words_merged():
    segs = SEGS + [seg('k1', 'Котельная.doc', 'акты испытания котлоагрегатов (3 шт.)'),
                   seg('k2', 'Котельная.doc', 'акты испытания циркуляционных насосов'),
                   seg('k3', 'Котельная.doc', 'Пункт 11.')]
    issues = {'missing': [
        {'kind': 'missing', 'title': 'Не указаны характеристики котлов для котельной', 'quotes': [{'id': 'k1', 'quote': 'котлоагрегатов (3 шт.)'}]},
        {'kind': 'missing', 'title': 'Не указаны характеристики насосов для котельной', 'quotes': [{'id': 'k2', 'quote': 'циркуляционных насосов'}]}],
        'empty': [{'kind': 'empty', 'title': 'Пустой пункт 11 перечня норм', 'quotes': [{'id': 'k3', 'quote': 'Пункт 11.'}]}],
        'conflict': [GUARANTEE, {**GUARANTEE, 'title': 'Гарантийный срок различается в ТЗ и контракте',
                                 'quotes': [{'id': 'a1', 'quote': 'Гарантийный срок на выполненные'}, {'id': 'b1', 'quote': 'Гарантийный срок на результат'}]}]}
    out = semantic.semantic_findings(segs, model='m', client=FakeClient(issues))
    titles = sorted(f.title for f in out)
    assert titles == ['Гарантийный срок различается', 'Не указаны характеристики котлов для котельной', 'Пустой пункт 11 перечня норм']
    boiler = next(f for f in out if 'котлов' in f.title)
    assert {e.segment_id for e in boiler.evidence} == {'k1', 'k2'}


def test_package_files_include_scans():
    client = FakeClient()
    seen = []
    orig = client.create

    def spy(**kw):
        seen.append(kw['messages'][1]['content'])
        return orig(**kw)
    client.chat.completions.create = spy
    semantic.semantic_findings(SEGS, model='m', client=client, package_files=['План школы.pdf', 'ТЗ.docx'])
    assert 'План школы.pdf' in seen[0].splitlines()[0]


def test_short_quote_only_from_named_fragment():
    segs = SEGS + [seg('l1', 'ЛОС.docx', 'Взвешенные вещества: С – + 0,25 мг/л')]
    issues = {'empty': [
        {'kind': 'empty', 'title': 'Обозначение «С –» не расшифровано', 'quotes': [{'id': 'l1', 'quote': 'С –'}]},
        {'kind': 'empty', 'title': 'Короткая цитата без фрагмента', 'quotes': [{'id': 'нет', 'quote': 'С –'}]}]}
    out = semantic.semantic_findings(segs, model='m', client=FakeClient(issues))
    assert [f.title for f in out] == ['Обозначение «С –» не расшифровано']


def test_missing_specification_variants_merged():
    segs = SEGS + [seg('s1', 'ТЗ.docx', 'в соответствии со Спецификацией'), seg('s2', 'Котельная.doc', 'согласно спецификации')]
    issues = {'missing': [
        {'kind': 'missing', 'title': 'Отсутствует спецификация на товар', 'quotes': [{'id': 's1', 'quote': 'со Спецификацией'}]},
        {'kind': 'missing', 'title': 'Отсутствует спецификация на модульную котельную', 'quotes': [{'id': 's2', 'quote': 'согласно спецификации'}]}]}
    out = semantic.semantic_findings(segs, model='m', client=FakeClient(issues))
    assert len(out) == 1 and len(out[0].evidence) == 2


def test_locate_handles_ellipsis_and_minor_wording_diff():
    s = seg('k#1', 'ТЗ.docx', 'Монтаж здания осуществляется силами Подрядчика и/или привлечённых третьих лиц за свой счёт.')
    by_id = {'k#1': s}
    # Эллипсис в середине цитаты
    e1 = semantic._locate({'id': 'k#1', 'quote': 'Монтаж здания осуществляется ... за свой счёт'}, by_id, [s])
    assert e1 is not None and e1.segment_id == 'k#1'
    # Пропущено одно слово, но ≥ 75 % значимых слов совпадает при точном segment_id
    e2 = semantic._locate({'id': 'k#1', 'quote': 'Монтаж здания осуществляется силами Подрядчика и третьих лиц'}, by_id, [s])
    assert e2 is not None and e2.segment_id == 'k#1'
    # Полностью выдуманная цитата по-прежнему отбрасывается
    assert semantic._locate({'id': 'k#1', 'quote': 'Поставка дизель-генератора мощностью 500 кВт'}, by_id, [s]) is None


def test_chunks_and_prompt_formatting():
    long_segs = [seg(f'f1#p{i}', 'Файл1.docx', 'Текст требования ' * 10) for i in range(4)]
    chunks = semantic._chunks(long_segs, limit=300)
    assert len(chunks) >= 2
    txt = semantic._prompt(chunks[0], ['Файл1.docx'])
    assert '=== Файл: Файл1.docx ===' in txt and '[f1#p0]' in txt
