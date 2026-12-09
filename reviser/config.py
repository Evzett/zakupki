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

LLM_BASE_URL = os.environ.get('ROUTERAI_BASE_URL', 'https://routerai.ru/api/v1')
LLM_API_KEY = os.environ.get('ROUTERAI_API_KEY', '')
LLM_MODEL = os.environ.get('REVISER_MODEL', 'deepseek/deepseek-v4-flash')
LLM_BATCH = int(os.environ.get('REVISER_BATCH', '12'))           # сегментов в одном запросе
LLM_CONCURRENCY = int(os.environ.get('REVISER_CONCURRENCY', '6'))
CACHE_DIR = Path(os.environ.get('REVISER_CACHE', ROOT / 'cache'))
