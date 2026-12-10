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

# Решение 10.12 (ZAKUP-120): прототип на защите — облачная модель через RouterAI, адрес и ключ только в .env
# (.env.example). Без .env — локальная Ollama: безопасное значение по умолчанию, тексты ТЗ из контура не уходят.
# Закрытый контур для пилота у АГЗ (ZAKUP-96) — в роадмапе, переключается этими же переменными.
LLM_BASE_URL = os.environ.get('ROUTERAI_BASE_URL', 'http://localhost:11434/v1')
LLM_API_KEY = os.environ.get('ROUTERAI_API_KEY', '') or 'local'   # Ollama ключ не проверяет
LLM_MODEL = os.environ.get('REVISER_MODEL', 'gemma4:26b')
# Модель для картинок (сканы, графические PDF) — тот же адрес и ключ, что у текстовой; пусто — не задана
VISION_MODEL = os.environ.get('REVISER_VISION_MODEL', '').strip()
LLM_BATCH = int(os.environ.get('REVISER_BATCH', '12'))           # сегментов в одном запросе
LLM_CONCURRENCY = int(os.environ.get('REVISER_CONCURRENCY', '6'))
CACHE_DIR = Path(os.environ.get('REVISER_CACHE', ROOT / 'cache'))

# ZAKUP-64: демо не должно висеть. Ограничиваем и один вызов, и весь этап; при срыве — откат на правила.
LLM_CALL_TIMEOUT = float(os.environ.get('REVISER_CALL_TIMEOUT', '20'))      # один запрос к LLM, с
LLM_RETRIES = int(os.environ.get('REVISER_RETRIES', '1'))                   # ретраев клиента OpenAI
EXTRACT_DEADLINE = float(os.environ.get('REVISER_EXTRACT_DEADLINE', '45'))  # весь этап извлечения, с
NORMS_HTTP_TIMEOUT = float(os.environ.get('REVISER_NORMS_TIMEOUT', '6'))    # один запрос статуса НПА, с
NORMS_DEADLINE = float(os.environ.get('REVISER_NORMS_DEADLINE', '20'))      # весь этап статусов НПА, с

# ZAKUP-97: GET /api/health. Стенд без модели (только правила и НПА) объявляется явно — тогда health ok и без LLM.
LLM_DISABLED = os.environ.get('REVISER_NO_LLM', '').strip().lower() in ('1', 'true', 'yes', 'on')
HEALTH_LLM_TIMEOUT = float(os.environ.get('REVISER_HEALTH_TIMEOUT', '3'))   # проверка модели в /api/health, с

# Распознавание сканов (reviser/ocr.py): REVISER_OCR_MODEL, иначе REVISER_VISION_MODEL, иначе модель для текста.
OCR_ENABLED = os.environ.get('REVISER_OCR', '1').strip().lower() not in ('0', 'false', 'no', 'off')
OCR_MODEL = os.environ.get('REVISER_OCR_MODEL', '')
OCR_MAX_PAGES = int(os.environ.get('REVISER_OCR_MAX_PAGES', '10'))      # страниц/картинок на файл
OCR_DPI = int(os.environ.get('REVISER_OCR_DPI', '150'))
OCR_CALL_TIMEOUT = float(os.environ.get('REVISER_OCR_TIMEOUT', '120'))   # план школы — ~50 с на страницу

# Смысловой проход (reviser/checkers/semantic.py): модель читает весь пакет без предфильтра.
SEMANTIC_ENABLED = os.environ.get('REVISER_SEMANTIC', '1').strip().lower() not in ('0', 'false', 'no', 'off')
SEMANTIC_CHUNK_CHARS = int(os.environ.get('REVISER_SEMANTIC_CHUNK', '150000'))  # символов текста на запрос
SEMANTIC_CALL_TIMEOUT = float(os.environ.get('REVISER_SEMANTIC_TIMEOUT', '240'))
# Модель смыслового прохода отдельно от извлечения чисел (ZAKUP-125): Gemma здесь слабая (1–2 находки),
# deepseek-v4-flash — 5–9. Пусто — та же, что REVISER_MODEL / модель задачи.
SEMANTIC_MODEL = os.environ.get('REVISER_SEMANTIC_MODEL', '').strip()
# Стабильность: между прогонами 5–12 находок. N прогонов объединяются (что нашлось хоть в одном — кандидат);
# упавший запрос повторяется; самопроверка — второй запрос «это действительно дефект?» по каждому кандидату.
SEMANTIC_RUNS = max(1, int(os.environ.get('REVISER_SEMANTIC_RUNS', '2')))
SEMANTIC_RETRIES = max(0, int(os.environ.get('REVISER_SEMANTIC_RETRIES', '1')))
SEMANTIC_VERIFY = os.environ.get('REVISER_SEMANTIC_VERIFY', '1').strip().lower() not in ('0', 'false', 'no', 'off')
