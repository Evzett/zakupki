"""ZAKUP-97: GET /api/health — локальность модели, ключ не утекает, ручка не виснет без Ollama."""
from __future__ import annotations

import asyncio
import socket
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from reviser import config, health
from reviser.api import app

KEY = 'sk-test-SECRET-1234567890'


@pytest.mark.parametrize('url, local', [
    ('http://ollama:11434/v1', True),
    ('https://routerai.ru/api/v1', False),
    ('http://localhost:11434/v1', True),
    ('http://LOCALHOST:11434', True),
    ('http://127.0.0.1:11434/v1', True),
    ('http://[::1]:11434/v1', True),
    ('http://10.1.2.3/v1', True),
    ('http://172.16.0.5/v1', True),
    ('http://172.31.255.1/v1', True),
    ('http://172.32.0.1/v1', False),        # за границей 172.16/12
    ('http://192.168.1.10:11434/v1', True),
    ('http://8.8.8.8/v1', False),
    ('http://ollama.:11434/v1', True),       # точка в конце FQDN не считается
    ('ollama:11434', True),                  # без схемы
    ('http://api.openai.com/v1', False),
    ('http://localhost.evil.com/v1', False),  # «localhost» в начале чужого домена
    ('http://user:pass@ollama:11434/v1', True),
    ('', False),
    ('http://', False),
])
def test_is_local_url(url, local):
    assert health.is_local_url(url) is local


@pytest.fixture
def stand(monkeypatch, tmp_path):
    """LibreOffice и кэш НПА есть, ключ — «секретный», модель по умолчанию включена."""
    (tmp_path / 'norms.sqlite').write_bytes(b'')
    monkeypatch.setattr(config, 'CACHE_DIR', tmp_path)
    monkeypatch.setattr(config, 'LLM_API_KEY', KEY)
    monkeypatch.setattr(config, 'LLM_BASE_URL', 'http://ollama:11434/v1')
    monkeypatch.setattr(config, 'LLM_DISABLED', False)
    monkeypatch.setattr(health, 'find_soffice', lambda: '/usr/bin/soffice')
    monkeypatch.setattr(health, 'have_msword', lambda: False)


def _mock_llm(monkeypatch, handler):
    monkeypatch.setattr(health, '_client', lambda timeout: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), timeout=timeout))


def test_health_ok_key_not_in_response(stand, monkeypatch):
    seen = {}

    def handler(req: httpx.Request):
        seen['url'], seen['auth'] = str(req.url), req.headers.get('authorization')
        return httpx.Response(200, json={'data': [{'id': 'gemma4:26b'}]})

    _mock_llm(monkeypatch, handler)
    with TestClient(app) as c:
        r = c.get('/api/health')
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {'ok', 'model', 'llm', 'llm_local', 'embed_model', 'vision_model', 'libreoffice', 'msword',
                         'archives', 'norms_cache', 'version'}
    assert body['ok'] is body['llm'] is body['llm_local'] is body['libreoffice'] is body['norms_cache'] is True
    assert body['model'] == config.LLM_MODEL
    assert seen == {'url': 'http://ollama:11434/v1/models', 'auth': f'Bearer {KEY}'}
    assert KEY not in r.text and 'SECRET' not in r.text


CLOUD = 'https://routerai.ru/api/v1'


@pytest.mark.parametrize('key_status, llm', [(200, True), (401, False), (403, False), (404, True)])
def test_health_cloud_checks_key(stand, monkeypatch, key_status, llm):
    """ZAKUP-120: у RouterAI /models открыт без ключа — неверный ключ ловим по /key (401/403).
    Нет ручки /key (404) — не облако с ключами, верим /models."""
    monkeypatch.setattr(config, 'LLM_BASE_URL', CLOUD)
    seen = []

    def handler(req: httpx.Request):
        seen.append((req.url.path, req.headers.get('authorization')))
        if req.url.path.endswith('/models'):
            return httpx.Response(200, json={'data': []})
        return httpx.Response(key_status, text=f'echo {KEY}')

    _mock_llm(monkeypatch, handler)
    with TestClient(app) as c:
        r = c.get('/api/health')
    body = r.json()
    assert body['llm'] is llm and body['ok'] is llm and body['llm_local'] is False
    assert seen == [('/api/v1/models', f'Bearer {KEY}'), ('/api/v1/key', f'Bearer {KEY}')]
    assert KEY not in r.text


def test_health_local_does_not_check_key(stand, monkeypatch):
    """Ollama ключ не проверяет и /key не знает: к ней только /models."""
    paths = []

    def handler(req):
        paths.append(req.url.path)
        return httpx.Response(200 if req.url.path.endswith('/models') else 404)

    _mock_llm(monkeypatch, handler)
    with TestClient(app) as c:
        assert c.get('/api/health').json()['llm'] is True
    assert paths == ['/v1/models']


def test_health_vision_model_and_archives(stand, monkeypatch):
    _mock_llm(monkeypatch, lambda req: httpx.Response(200))
    monkeypatch.setattr(config, 'VISION_MODEL', 'qwen/qwen3-vl-30b-a3b-instruct')
    monkeypatch.setattr(health, 'can_unpack', lambda suffix: suffix == '.7z')   # 7z есть, RAR — нет
    with TestClient(app) as c:
        body = c.get('/api/health').json()
    assert body['vision_model'] == 'qwen/qwen3-vl-30b-a3b-instruct'
    assert body['archives'] is False and body['ok'] is True      # без RAR стенд жив, архивы — предупреждение
    monkeypatch.setattr(config, 'VISION_MODEL', '')
    monkeypatch.setattr(health, 'can_unpack', lambda suffix: True)
    with TestClient(app) as c:
        body = c.get('/api/health').json()
    assert body['vision_model'] is None and body['archives'] is True


def test_health_llm_error_status(stand, monkeypatch):
    _mock_llm(monkeypatch, lambda req: httpx.Response(401, text=f'bad key {KEY}'))
    with TestClient(app) as c:
        r = c.get('/api/health')
    assert r.json()['llm'] is False and r.json()['ok'] is False
    assert KEY not in r.text


def test_health_does_not_hang(stand, monkeypatch):
    """Модель «зависла» (медленный ответ): ручка отвечает за потолок таймаута, llm=false."""
    async def handler(req):
        await asyncio.sleep(30)
        return httpx.Response(200)

    _mock_llm(monkeypatch, handler)
    monkeypatch.setattr(config, 'HEALTH_LLM_TIMEOUT', 0.3)
    with TestClient(app) as c:
        t = time.monotonic()
        r = c.get('/api/health')
        elapsed = time.monotonic() - t
    assert elapsed < 2
    assert r.json()['llm'] is False and r.json()['ok'] is False


def test_health_unreachable_llm_real_socket(stand, monkeypatch):
    """Без моков транспорта: порт закрыт (как Ollama не запущена) — быстрый llm=false."""
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    monkeypatch.setattr(config, 'LLM_BASE_URL', f'http://127.0.0.1:{port}/v1')
    with TestClient(app) as c:
        t = time.monotonic()
        r = c.get('/api/health')
    assert time.monotonic() - t < config.HEALTH_LLM_TIMEOUT + 1
    assert r.json()['llm'] is False and r.json()['llm_local'] is True


def test_health_no_llm_mode(stand, monkeypatch):
    """REVISER_NO_LLM=1: стенд сознательно без модели — ok без llm, но кэш НПА и LibreOffice всё равно нужны."""
    _mock_llm(monkeypatch, lambda req: httpx.Response(503))
    monkeypatch.setattr(config, 'LLM_DISABLED', True)
    with TestClient(app) as c:
        assert c.get('/api/health').json()['ok'] is True
        monkeypatch.setattr(health, 'find_soffice', lambda: None)
        body = c.get('/api/health').json()
    assert body['ok'] is False and body['libreoffice'] is False


def test_health_msword_instead_of_libreoffice(stand, monkeypatch):
    """ZAKUP-120: ноутбук с Windows и MS Word без LibreOffice — .doc читается через Word, стенд ok."""
    _mock_llm(monkeypatch, lambda req: httpx.Response(200))
    monkeypatch.setattr(health, 'find_soffice', lambda: None)
    monkeypatch.setattr(health, 'have_msword', lambda: True)
    with TestClient(app) as c:
        body = c.get('/api/health').json()
    assert body['libreoffice'] is False and body['msword'] is True and body['ok'] is True


def test_health_no_norms_cache(stand, monkeypatch, tmp_path):
    _mock_llm(monkeypatch, lambda req: httpx.Response(200))
    monkeypatch.setattr(config, 'CACHE_DIR', tmp_path / 'empty')
    with TestClient(app) as c:
        body = c.get('/api/health').json()
    assert body['norms_cache'] is False and body['ok'] is False and body['llm'] is True


def test_health_live_skips_checks(stand, monkeypatch):
    """?live=1 для HEALTHCHECK контейнера: к модели не ходит, ok даже без Ollama."""
    def handler(req):
        raise AssertionError('live не должен ходить к модели')

    _mock_llm(monkeypatch, handler)
    monkeypatch.setenv('REVISER_VERSION', 'abc1234')
    with TestClient(app) as c:
        body = c.get('/api/health?live=1').json()
    assert body == {'ok': True, 'live': True, 'version': 'abc1234'}
