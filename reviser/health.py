"""GET /api/health (ZAKUP-97): что работает на стенде — модель (и локальная ли она), LibreOffice, кэш НПА.

Ответ: {"ok", "model", "llm", "llm_local", "embed_model", "libreoffice", "norms_cache", "version"}.

- llm — GET {LLM_BASE_URL}/models ответил 200. Жёсткий потолок HEALTH_LLM_TIMEOUT (3 с) на весь запрос,
  включая DNS и медленный ответ: ручка не висит, когда Ollama не запущена.
- llm_local — адрес модели в локальной сети (is_local_url): тексты ТЗ не уходят из контура.
- ok = libreoffice and norms_cache and (llm or LLM_DISABLED).
  Ключ теперь есть всегда (по умолчанию 'local' для Ollama), поэтому «нет ключа» больше не значит «режим без
  модели». Стенд без модели (только правила и НПА, режим quick) объявляется явно: REVISER_NO_LLM=1. Иначе
  недоступная модель — это поломка, ok=false, и неважно, локальная она или облачная.
- ?live=1 — только «процесс жив» ({"ok": true, "live": true, "version"}), без похода к модели и проверок:
  для HEALTHCHECK контейнера, который не должен падать из-за того, что Ollama ещё не поднялась.

Ключ модели уходит только в заголовок Authorization запроса к модели; в ответ, логи и тексты ошибок не попадает.
"""
from __future__ import annotations

import asyncio
import ipaddress
import os
from pathlib import Path
from urllib.parse import urlparse

import httpx

from . import config
from .extract.embed import EMBED_MODEL
from .ingest import find_soffice


def is_local_url(url: str) -> bool:
    """Хост из URL в локальной сети: localhost, loopback (127.0.0.1, ::1), частный IP (10.*, 172.16–31.*,
    192.168.*, fc00::/7, link-local) или имя без точки (имя контейнера, например ollama)."""
    url = (url or '').strip()
    if url and '://' not in url:
        url = '//' + url                      # 'ollama:11434' без схемы — тоже адрес
    try:
        host = urlparse(url).hostname         # без порта и [] у IPv6, в нижнем регистре
    except ValueError:
        return False
    host = (host or '').rstrip('.')
    if not host:
        return False
    if host == 'localhost' or host.endswith('.localhost'):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return '.' not in host                # имя контейнера / хоста в локальной сети
    return ip.is_loopback or ip.is_private or ip.is_link_local


def _client(timeout: float) -> httpx.AsyncClient:
    """Отдельной функцией — чтобы тесты подменяли транспорт, не трогая сеть."""
    return httpx.AsyncClient(timeout=timeout, follow_redirects=False)


async def check_llm() -> bool:
    timeout = config.HEALTH_LLM_TIMEOUT
    url = config.LLM_BASE_URL.rstrip('/') + '/models'

    async def probe() -> bool:
        async with _client(timeout) as c:
            r = await c.get(url, headers={'Authorization': f'Bearer {config.LLM_API_KEY}'})
            return r.status_code == 200

    try:
        return await asyncio.wait_for(probe(), timeout)
    except Exception:                         # таймаут, нет хоста, отказ в соединении — модель недоступна
        return False                          # текст ошибки не возвращаем: в нём может оказаться адрес с ключом


def libreoffice() -> bool:
    return find_soffice() is not None


def norms_cache() -> bool:
    return (Path(config.CACHE_DIR) / 'norms.sqlite').is_file()


def version() -> str:
    return os.environ.get('REVISER_VERSION') or 'dev'


async def health(live: bool = False) -> dict:
    if live:
        return {'ok': True, 'live': True, 'version': version()}
    llm = await check_llm()
    lo, cache = libreoffice(), norms_cache()
    return {'ok': lo and cache and (llm or config.LLM_DISABLED),
            'model': config.LLM_MODEL, 'llm': llm, 'llm_local': is_local_url(config.LLM_BASE_URL),
            'embed_model': EMBED_MODEL, 'libreoffice': lo, 'norms_cache': cache, 'version': version()}
