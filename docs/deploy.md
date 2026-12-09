# Стенд и деплой

Владелец: **Антон** (DevOps).

## Запуск в Docker

```bash
cp .env.example .env              # вписать ROUTERAI_API_KEY
mkdir -p data/demo cache          # в data/demo положить пакет «Хета» (не из git)
docker compose up --build -d      # http://localhost:8000
docker compose logs -f
```

Образ: Python 3.12, LibreOffice без GUI (конвертация `.doc` → `.docx` с таблицами), antiword как
запасной путь. Проверка живости (HEALTHCHECK образа) — `GET /api/health?live=1`: только «процесс жив»,
к модели не ходит, поэтому контейнер не помечается больным, пока Ollama поднимается или кэш не прогрет.

## Состояние стенда — `GET /api/health` (ZAKUP-97)

```bash
curl http://localhost:8000/api/health
# {"ok": true, "model": "gemma4:26b", "llm": true, "llm_local": true, "embed_model": "bge-m3",
#  "libreoffice": true, "norms_cache": true, "version": "9171a6a"}
```

- `llm` — `GET {ROUTERAI_BASE_URL}/models` ответил 200 (потолок 3 с, `REVISER_HEALTH_TIMEOUT`);
- `llm_local` — модель в локальной сети (localhost, имя контейнера `ollama`, частные IP): закрытый контур;
- `norms_cache` — есть `cache/norms.sqlite`; `libreoffice` — найден `soffice`;
- `ok` = LibreOffice и кэш НПА и модель отвечает. Стенд сознательно без модели (только правила и НПА) —
  `REVISER_NO_LLM=1` в `.env`, тогда `ok` не требует `llm`;
- `version` — `REVISER_VERSION` (`docker build --build-arg REVISER_VERSION=$(git rev-parse --short HEAD) .`), иначе `dev`.

Ключ модели в ответ и логи не попадает.

## Что смонтировано

| В контейнере | С хоста | Зачем |
| --- | --- | --- |
| `/app/cache` | `./cache` | SQLite-кэш статусов НПА. Прогреть до защиты: `python -m reviser run data/demo --out out/warm` |
| `/app/data/demo` | `./data/demo` | пакет для кнопки «Демо» |

Ключ RouterAI передаётся только через `.env`; в образ и в git он не попадает.

## Если на защите нет сети

1. Кэш НПА прогрет заранее — статусы берутся из него.
2. Без LLM: в интерфейсе включить экстрактор на правилах (или `python -m reviser run … --no-llm`).
3. Запасное видео демо (ZAKUP-35).

## CI

`.github/workflows/ci.yml` на каждый push в `main` и на pull request:
- тесты солвера (4 обязательных противоречия, без LLM и сети);
- схема `contracts/schema.json` совпадает с кодом;
- образ Docker собирается.
