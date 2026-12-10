"""Эмбеддинги «объект | параметр» для группировки требований (baai/bge-m3 через тот же API).

Если эндпоинт недоступен — возвращаем None, солвер работает по основам слов и словарю синонимов.
"""
from __future__ import annotations

import os

from .. import config
from ..contracts import Requirement

EMBED_MODEL = os.environ.get('REVISER_EMBED_MODEL', 'bge-m3')  # Ollama; в RouterAI — baai/bge-m3


def embed_texts(texts: list[str], client=None) -> list | None:
    """Векторы bge-m3 для списка строк (тем же API, пачками по 64). None — эндпоинт недоступен."""
    if not texts or not config.LLM_API_KEY:
        return None
    try:
        from .llm import make_client
        client = client or make_client()
        out: list = []
        for i in range(0, len(texts), 64):
            resp = client.embeddings.create(model=EMBED_MODEL, input=texts[i:i + 64])
            out.extend(d.embedding for d in resp.data)
        return out
    except Exception:  # noqa: BLE001
        return None


def embed_requirements(reqs: list[Requirement], client=None) -> dict | None:
    vecs = embed_texts([f'{r.object} | {r.parameter}' for r in reqs], client) if reqs else None
    return {r.req_id: v for r, v in zip(reqs, vecs)} if vecs else None
