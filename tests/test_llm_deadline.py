"""ZAKUP-64: этап извлечения не виснет — дедлайн на весь этап, откат пачек на правила."""
from __future__ import annotations

import json
import time

from reviser.contracts import Loc, Segment
from reviser.extract.llm import extract_requirements


class _Completions:
    def __init__(self, fn):
        self._fn = fn

    def create(self, **kw):
        return self._fn(kw)


class _Chat:
    def __init__(self, fn):
        self.completions = _Completions(fn)


class FakeClient:
    """Минимальный OpenAI-совместимый клиент: вызывает переданную функцию вместо сети."""
    def __init__(self, fn):
        self.chat = _Chat(fn)


def _resp(content: str):
    msg = type('M', (), {'content': content})()
    return type('R', (), {'usage': None, 'choices': [type('C', (), {'message': msg})()]})()


def _seg(i: int) -> Segment:
    return Segment(segment_id=f's{i}', file='tz.docx', loc=Loc(kind='para', para=i),
                   text='мощность не менее 0,1 МВт')


def test_success_no_fallback():
    req = {'segment_id': 's0', 'object': 'котёл', 'parameter': 'мощность', 'operator': '>=',
           'value': 0.1, 'unit': 'МВт', 'quote': 'не менее 0,1 МВт'}
    client = FakeClient(lambda kw: _resp(json.dumps({'requirements': [req]})))
    reqs, stats = extract_requirements([_seg(0)], client=client, batch_size=1)
    assert len(reqs) == 1 and not stats.fallback_ids and not stats.timed_out


def test_api_error_falls_back():
    def boom(kw):
        raise RuntimeError('502 upstream')
    reqs, stats = extract_requirements([_seg(0), _seg(1)], client=FakeClient(boom), batch_size=1)
    assert reqs == []
    assert set(stats.fallback_ids) == {'s0', 's1'}       # обе пачки уходят на правила
    assert stats.errors


def test_stage_deadline_times_out():
    def slow(kw):
        time.sleep(1.0)
        return _resp('{"requirements": []}')
    t0 = time.perf_counter()
    reqs, stats = extract_requirements([_seg(0)], client=FakeClient(slow), batch_size=1, deadline=0.2)
    elapsed = time.perf_counter() - t0
    assert stats.timed_out and stats.fallback_ids == ['s0']
    assert elapsed < 0.9                                 # не ждём зависший вызов (sleep 1.0)
