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
запасной путь. Проверка живости — `GET /api/config`.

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
