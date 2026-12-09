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

## Смоук-тест перед защитой (ZAKUP-100)

`scripts/smoke.py` прогоняет пакет через API стенда до Word: health → проверка → замечания → отчёт и рецензии.
Нужны только `httpx` и `python-docx` (pytest не нужен), запускать можно с любой машины, откуда виден стенд.

```bash
python scripts/smoke.py --url http://localhost:8000              # «Хета» из data/demo, с локальной моделью
python scripts/smoke.py --url http://localhost:8000 --no-llm     # без модели: только правила и НПА
python scripts/smoke.py --dir путь/к/пакету --no-llm             # свой пакет через POST /api/jobs
python scripts/smoke.py --files a.docx b.docx --gold --no-llm    # свой пакет + сверка с эталоном case1
```

Шаги и что считается **ЗЕЛЁНЫМ** (код выхода 0; любой не прошедший шаг — **КРАСНЫЙ**, код 1, с причиной):

1. `GET /api/health` (нет ручки — `/api/config`) отвечает. Печатаются поля health (ключа в ответе нет).
   Без `--no-llm` модель должна отвечать (`llm=true`); если `llm_local=false` — громкое предупреждение: тексты ТЗ
   уйдут наружу, на защите так нельзя. С `--no-llm` `ok=false` из-за модели — не ошибка.
   Нет LibreOffice или кэша НПА — предупреждение (`.doc` котельной без таблиц, без сети нет статусов НПА).
2. `POST /api/demo` (или `/api/jobs` с `--files`/`--dir`) → `job_id`; `GET /api/jobs/{id}` раз в 2 с, пока
   `stage=done` (не `failed`) и не дольше 5 минут (`--timeout`). Нет пакета на сервере — «положите пакет в data/demo».
3. В `result.findings` есть противоречия в числах (`arithmetic`, `value_mismatch`, `threshold_mismatch`,
   `unit_mismatch`). Для «Хеты» и с `--gold` найдены **все** обязательные ошибки `data/gold/case1.json`
   (`required: true`) — тем же сопоставлением по типу и цитатам, что `tests/e2e/test_case1.py`.
4. `report.docx` открывается python-docx; в `review.zip` каждый `.docx` открывается, комментарии
   (`word/comments.xml`) есть хотя бы в одном (файл без замечаний — предупреждение).

Сетевые ошибки и таймауты — КРАСНЫЙ с понятной причиной, без трейсбека. Тест скрипта без сети —
`tests/test_smoke.py` (TestClient, синтетический пакет из цитат эталона).

## CI

`.github/workflows/ci.yml` на каждый push в `main` и на pull request:
- тесты солвера (4 обязательных противоречия, без LLM и сети);
- схема `contracts/schema.json` совпадает с кодом;
- образ Docker собирается.
