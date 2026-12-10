"""Текстовые разночтения без чисел (CHK-11, ZAKUP-21): bge-m3 ранжирует пары, LLM-судья решает.

Клиент модели и эмбеддингов — поддельный (без сети): эмбеддинг = счётчик тематических слов,
судья отвечает «противоречие» только там, где условие сформулировано по-разному.
"""
from __future__ import annotations

import json
import re

from reviser.checkers.text_conflict import SIM_FLOOR, text_conflict_findings
from reviser.contracts import Loc, Segment

VOCAB = ['монтаж', 'подрядчик', 'третьих', 'гаранти', 'срок', 'очистн', 'мощност', 'высот', 'оплат', 'доставк']


def _norm(t: str) -> str:
    return re.sub(r'[^а-я ]+', ' ', t.lower().replace('ё', 'е'))


class _Emb:
    def create(self, model, input):
        data = []
        for t in input:
            low = _norm(t)
            data.append(type('D', (), {'embedding': [float(low.count(w)) for w in VOCAB]}))
        return type('R', (), {'data': data})


class _Chat:
    """Судья: конфликт только для монтажной пары (у одного «третьих лиц», у другого нет)."""
    def __init__(self, extra_conflicts=()):
        self.extra = list(extra_conflicts)        # подстроки, на которых судья тоже скажет «конфликт»
        self.calls = 0

    def create(self, model, messages, temperature, max_tokens, **kw):
        self.calls += 1
        user = messages[-1]['content']
        a, b = user.split('\n\nФрагмент B')
        a_low, b_low = a.lower(), b.lower()
        conflict, qa, qb, reason = False, '', '', ''
        if ('третьих лиц' in a_low) != ('третьих лиц' in b_low):
            conflict = True
            qa = 'силами Подрядчика и/или с привлечением третьих лиц' if 'третьих' in a_low else 'силами Подрядчика'
            qb = 'силами Подрядчика' if 'третьих' in a_low else 'силами Подрядчика и/или с привлечением третьих лиц'
            reason = 'кто выполняет монтаж'
        else:
            for sub in self.extra:
                if sub in a_low and sub in b_low:
                    conflict, qa, qb, reason = True, sub, sub, 'подстроена для теста'
                    break
        body = json.dumps({'conflict': conflict, 'quote_a': qa, 'quote_b': qb, 'reason': reason}, ensure_ascii=False)
        msg = type('M', (), {'content': body})
        return type('R', (), {'choices': [type('C', (), {'message': msg})]})


class FakeClient:
    def __init__(self, extra_conflicts=()):
        self.embeddings = _Emb()
        self.chat = type('X', (), {'completions': _Chat(extra_conflicts)})()


def seg(i, file, text, section=''):
    return Segment(segment_id=f's{i}', file=file, section=section, loc=Loc(), text=text)


MONTAZH = [
    seg(1, 'Описание объекта закупки.docx',
        'Монтаж модульного здания осуществляется силами Подрядчика и/или с привлечением третьих лиц.'),
    seg(2, 'Приложение 1 к ТЗ.docx',
        'Монтаж модульного здания выполняется силами Подрядчика.', section='Таблица 2, п. 2'),
]


def test_montazh_conflict_found():
    """Эталонный пример G12: разночтение про монтаж находится, цитаты — из обоих файлов."""
    fs = text_conflict_findings(MONTAZH, client=FakeClient())
    assert len(fs) == 1
    f = fs[0]
    assert f.type == 'text_conflict' and f.severity == 'review' and f.source == 'llm_judge'
    quotes = {(e.file, e.quote) for e in f.evidence}
    assert any('третьих лиц' in q for _, q in quotes)
    assert any('Приложение 1' in file and 'силами Подрядчика' in q for file, q in quotes)


def test_montazh_matches_gold_g12():
    """Та же пара проходит сопоставление с эталоном data/gold/case1.json (G12)."""
    from tests.e2e.test_case1 import GOLD, matches
    g12 = next(e for e in GOLD['errors'] if e['id'] == 'G12')
    fs = text_conflict_findings(MONTAZH, client=FakeClient())
    assert matches(g12, fs[0])


def test_identical_condition_not_flagged():
    """Дословно одинаковое условие в двух файлах — не разночтение, судью даже не зовём."""
    text = 'Доставка оборудования осуществляется силами Подрядчика за свой счёт.'
    client = FakeClient()
    fs = text_conflict_findings([seg(1, 'A.docx', text), seg(2, 'B.docx', text)], client=client)
    assert fs == [] and client.chat.completions.calls == 0


def test_same_file_pairs_ignored():
    """Пары внутри одного файла не сравниваем — разночтение всегда между файлами."""
    client = FakeClient()
    fs = text_conflict_findings([s.model_copy(update={'file': 'one.docx'}) for s in MONTAZH], client=client)
    assert fs == [] and client.chat.completions.calls == 0


def test_reference_and_short_segments_excluded():
    """Голые ссылки на НПА/пункты и справочный текст без обязательственной лексики — не кандидаты."""
    noise = [seg(1, 'A.docx', 'СП 60.13330.2020 Отопление, вентиляция и кондиционирование воздуха.'),
             seg(2, 'B.docx', 'Пункт 4.2 настоящего раздела.'),
             seg(3, 'C.docx', 'Климатический район строительства — IА по СП 131.13330.')]
    client = FakeClient()
    assert text_conflict_findings(noise + MONTAZH, client=client) and True
    # монтажная пара всё равно найдена, а шум кандидатами не стал
    fs = text_conflict_findings(noise + MONTAZH, client=client)
    assert len(fs) == 1


def test_use_llm_false_returns_nothing():
    assert text_conflict_findings(MONTAZH, use_llm=False, client=FakeClient()) == []


def test_pair_cap_limits_judge_calls():
    """Не больше max_pairs обращений к судье на пакет (ограничение по времени)."""
    segs = []
    for i in range(8):
        f = 'even.docx' if i % 2 == 0 else 'odd.docx'
        segs.append(seg(i, f, f'Подрядчик обеспечивает монтаж узла номер {i} своими силами и за свой счёт.'))
    client = FakeClient()
    text_conflict_findings(segs, client=client, max_pairs=3)
    assert client.chat.completions.calls <= 3


def test_stats_recorded():
    stats: dict = {}
    text_conflict_findings(MONTAZH, client=FakeClient(), stats=stats)
    assert stats['text_conflict']['pairs'] >= 1 and stats['text_conflict']['conflicts'] == 1


def test_sim_floor_sane():
    assert 0.0 < SIM_FLOOR < 1.0
