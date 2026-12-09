"""Настройки из .env (без сторонних зависимостей). Ключ API никогда не пишется в код и логи."""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load_env(path: Path = ROOT / '.env') -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            os.environ.setdefault(k.strip(), v.strip())


load_env()

# По умолчанию — локальная модель в Ollama: АГЗ запрещает отправлять тексты ТЗ в облако (звонок 09.12).
# Облачный адрес (RouterAI) задаётся в .env вручную и только для разработки на открытых данных.
LLM_BASE_URL = os.environ.get('ROUTERAI_BASE_URL', 'http://localhost:11434/v1')
LLM_API_KEY = os.environ.get('ROUTERAI_API_KEY', '') or 'local'   # Ollama ключ не проверяет
LLM_MODEL = os.environ.get('REVISER_MODEL', 'gemma4:26b')
LLM_BATCH = int(os.environ.get('REVISER_BATCH', '12'))           # сегментов в одном запросе
LLM_CONCURRENCY = int(os.environ.get('REVISER_CONCURRENCY', '6'))
CACHE_DIR = Path(os.environ.get('REVISER_CACHE', ROOT / 'cache'))
