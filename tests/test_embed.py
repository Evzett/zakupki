"""Полное покрытие reviser/extract/embed.py без сетевых вызовов."""
from types import SimpleNamespace

from reviser import config
from reviser.contracts import Requirement
from reviser.extract.embed import embed_requirements


def _req(i):
    return Requirement(req_id=f'r{i}', segment_id=f's{i}', object='котёл', parameter='мощность',
                       operator='=', value=1.0, unit='МВт', quote='1 МВт')


def test_embed_returns_none_without_reqs_or_key(monkeypatch):
    monkeypatch.setattr(config, 'LLM_API_KEY', 'k')
    assert embed_requirements([]) is None

    monkeypatch.setattr(config, 'LLM_API_KEY', '')
    assert embed_requirements([_req(0)]) is None


def test_embed_batches_and_handles_errors(monkeypatch):
    monkeypatch.setattr(config, 'LLM_API_KEY', 'k')
    calls = []

    class FakeEmb:
        def create(self, model, input):
            calls.append(len(input))
            return SimpleNamespace(data=[SimpleNamespace(embedding=[float(i), 1.0]) for i in range(len(input))])

    reqs = [_req(i) for i in range(70)]
    out = embed_requirements(reqs, client=SimpleNamespace(embeddings=FakeEmb()))
    assert out is not None and len(out) == 70 and calls == [64, 6]

    class BoomEmb:
        def create(self, **kwargs):
            raise RuntimeError('no endpoint')

    assert embed_requirements([_req(0)], client=SimpleNamespace(embeddings=BoomEmb())) is None
