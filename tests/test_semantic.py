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
