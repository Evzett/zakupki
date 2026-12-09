"""Эмбеддинги «объект | параметр» для группировки требований (baai/bge-m3 через тот же API).

Если эндпоинт недоступен — возвращаем None, солвер работает по основам слов и словарю синонимов.
"""
from __future__ import annotations

import os

from .. import config
from ..contracts import Requirement

EMBED_MODEL = os.environ.get('REVISER_EMBED_MODEL', 'bge-m3')  # Ollama; в RouterAI — baai/bge-m3


def embed_requirements(reqs: list[Requirement], client=None) -> dict | None:
    if not reqs or not config.LLM_API_KEY:
        return None
    try:
        from .llm import make_client
        client = client or make_client()
        texts = [f'{r.object} | {r.parameter}' for r in reqs]
        out = {}
        for i in range(0, len(texts), 64):
            resp = client.embeddings.create(model=EMBED_MODEL, input=texts[i:i + 64])
            for r, d in zip(reqs[i:i + 64], resp.data):
                out[r.req_id] = d.embedding
        return out
    except Exception:  # noqa: BLE001
        return None
