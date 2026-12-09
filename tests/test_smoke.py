"""scripts/smoke.py (ZAKUP-100) против приложения в TestClient: без сети и модели, режим --no-llm."""
from __future__ import annotations

import importlib.util
import io
import re
from pathlib import Path

import pytest
from docx import Document
import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('smoke', ROOT / 'scripts' / 'smoke.py')
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


@pytest.fixture
def client(monkeypatch, tmp_path):
    from reviser import api, health

    async def no_llm():
        return False
    monkeypatch.setattr(health, 'check_llm', no_llm)                # к Ollama не ходим
    monkeypatch.setattr(api, 'DEMO_DIR', tmp_path / 'нет-демо')       # на сервере нет пакета «Хета»
    with TestClient(api.app) as c:
        yield c


@pytest.fixture
def package(tmp_path) -> Path:
    """Пакет из цитат обязательных ошибок эталона case1, по своим файлам (как synthetic_package в e2e)."""
    d = tmp_path / 'pkg'
    d.mkdir()
    by_file: dict[str, list[tuple[str, str]]] = {}
    for e in smoke.load_required():
        for ev in e['evidence']:
            by_file.setdefault(ev['file'], []).append((ev.get('section') or e['title'], ev['quote']))
    for name, blocks in by_file.items():
        doc = Document()
        for i, (section, text) in enumerate(blocks, 1):
            doc.add_paragraph(section if re.match(r'^\d', section) else f'{i}. {section}')
            doc.add_paragraph(text)
        doc.save(str(d / (Path(name).stem + '.docx')))
    return d


def run(client, *argv) -> tuple[int, str]:
    out = io.StringIO()
    code = smoke.main(['--url', 'http://testserver', '--no-llm', '--interval', '0.2', '--timeout', '120', *argv],
                      client=client, out=out)
    return code, out.getvalue()


def test_synthetic_package_green(client, package):
    code, text = run(client, '--dir', str(package), '--gold')
    assert code == 0, text
    assert 'ЗЕЛЁНЫЙ' in text
    n = len(smoke.load_required())
    assert f'обязательные по цитатам (как e2e): {n}/{n}' in text
    assert 'с комментариями: 0' not in text


def test_files_without_gold(client, package):
    code, text = run(client, '--files', *map(str, sorted(package.iterdir())))
    assert code == 0, text
    assert 'сверка с эталоном case1 пропущена' in text


def test_no_demo_package_red(client):
    code, text = run(client)
    assert code == 1, text
    assert 'КРАСНЫЙ' in text and 'data/demo' in text


def test_llm_unavailable_red_without_no_llm(client):
    out = io.StringIO()
    code = smoke.main(['--url', 'http://testserver'], client=client, out=out)
    assert code == 1
    assert 'недоступна' in out.getvalue() and '--no-llm' in out.getvalue()


def test_unreachable_server_red_without_traceback():
    out = io.StringIO()
    with httpx.Client(base_url='http://127.0.0.1:9', trust_env=False, timeout=2) as c:   # порт discard: никто не слушает
        code = smoke.main(['--url', 'http://127.0.0.1:9', '--no-llm'], client=c, out=out)
    text = out.getvalue()
    assert code == 1
    assert 'не отвечает' in text and 'Traceback' not in text


def test_matcher_rejects_wrong_value():
    g = next(e for e in smoke.load_required() if e['id'] == 'G03')
    f = {'type': g['type'], 'title': 'Разные пороги: высота помещений',
         'evidence': [{'file': ev['file'], 'quote': ev['quote']} for ev in g['evidence']]}
    assert smoke.matches(g, f)
    f['evidence'][1]['quote'] = f['evidence'][1]['quote'].replace('2,75', '2,80')
    assert not smoke.matches(g, f)
    assert not smoke.matches(g, {**f, 'type': 'unit_mismatch'})


def test_health_key_not_printed(client, monkeypatch):
    from reviser import config
    monkeypatch.setattr(config, 'LLM_API_KEY', 'sk-секрет-123')
    code, text = run(client)
    assert code == 1 and 'sk-секрет-123' not in text
