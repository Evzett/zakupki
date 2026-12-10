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
запасной путь, 7-Zip и bsdtar для архивов `.7z` / `.rar`. Проверка живости (HEALTHCHECK образа) — `GET /api/health?live=1`: только «процесс жив»,
к модели не ходит, поэтому контейнер не помечается больным, пока Ollama поднимается или кэш не прогрет.

## Модель: RouterAI (решение 10.12, ZAKUP-120)

Прототип на защите работает с облачной моделью через RouterAI; локальную модель не поднимаем.
Ключ — у Насти, кладётся **только** в `.env` на стенде (`.env` в `.gitignore`, в образ не попадает):

```ini
ROUTERAI_BASE_URL=https://routerai.ru/api/v1
ROUTERAI_API_KEY=<ключ>
REVISER_MODEL=deepseek/deepseek-v4-flash         # лучший по цене/времени на «Хете», docs/models-full-package.md
REVISER_EMBED_MODEL=baai/bge-m3
REVISER_VISION_MODEL=qwen/qwen3-vl-30b-a3b-instruct   # картинки и сканы: тот же адрес и ключ
```

Смысловой проход (`reviser/checkers/semantic.py`, ZAKUP-125) настраивается отдельно:

| Переменная | По умолчанию | Что делает |
|---|---|---|
| `REVISER_SEMANTIC_MODEL` | = `REVISER_MODEL` | модель смыслового прохода; Gemma здесь слабая, deepseek-v4-flash — лучше |
| `REVISER_SEMANTIC_RUNS` | 2 | прогонов; находки объединяются (модель от прогона к прогону находит разное) |
| `REVISER_SEMANTIC_RETRIES` | 1 | повторов упавшего запроса (таймаут, 5xx) |
| `REVISER_SEMANTIC_VERIFY` | 1 | самопроверка: по каждому кандидату запрос «это действительно дефект?» |
| `REVISER_SEMANTIC_TIMEOUT` | 240 | таймаут одного запроса, с |
| `REVISER_SEMANTIC` | 1 | `0` — выключить проход совсем |

Стоимость: 2 прогона × 5 видов запросов + по короткому запросу на кандидата — примерно вдвое дороже
одного прогона. В `result.json` → `stats.semantic`: находки по прогонам (`per_run`), во скольких прогонах
нашлось каждое (`votes`), что отсеяла самопроверка (`rejected_by_check`), сколько запросов упало (`failed_calls`).

Имена моделей — из каталога `https://routerai.ru/api/v1/models` (открыт без ключа; у vision-модели
в `architecture.input_modalities` есть `image`). Закрытый контур с Ollama (ZAKUP-96) — в роадмапе,
переключается теми же переменными (см. закомментированный блок в `.env.example`).

## Ноутбук защиты (Windows, без Docker) — чек-лист

1. **7-Zip** — https://www.7-zip.org (x64). В PATH добавлять не нужно: сервер находит
   `C:\Program Files\7-Zip\7z.exe` сам. Нужен для `.rar` и `.7z`; `.zip` читается и без него.
2. **LibreOffice** — https://www.libreoffice.org (находится в `C:\Program Files\LibreOffice` сам).
   Нет — подойдёт установленный **MS Word**: `.doc` переведёт он (`msword: true`), но отчёта в PDF не будет.
3. `copy .env.example .env`, вписать `ROUTERAI_API_KEY`; `python -m reviser serve`.
4. `curl http://localhost:8000/api/health` — должно быть `"ok": true, "llm": true, "archives": true` и
   `"libreoffice": true` (или `"msword": true`).
5. Пакет «Хета» — в `data/demo` (или `REVISER_DEMO_DIR`), смоук: `python scripts/smoke.py --url http://localhost:8000`
   → **ЗЕЛЁНЫЙ**.

## Состояние стенда — `GET /api/health` (ZAKUP-97)

```bash
curl http://localhost:8000/api/health
# {"ok": true, "model": "deepseek/deepseek-v4-flash", "llm": true, "llm_local": false,
#  "embed_model": "baai/bge-m3", "vision_model": "qwen/qwen3-vl-30b-a3b-instruct", "libreoffice": true,
#  "msword": false, "archives": true, "norms_cache": true, "version": "9171a6a"}
```

- `llm` — `GET {ROUTERAI_BASE_URL}/models` ответил 200 (потолок 3 с, `REVISER_HEALTH_TIMEOUT`); у облака
  `/models` открыт без ключа, поэтому ещё `GET …/key`: 401/403 — ключ не принят, `llm: false`;
- `llm_local` — модель в локальной сети (localhost, имя контейнера `ollama`, частные IP): закрытый контур;
- `vision_model` — `REVISER_VISION_MODEL` или `null`;
- `norms_cache` — есть `cache/norms.sqlite`; `libreoffice` — найден `soffice`; `msword` — есть MS Word (Windows);
- `archives` — есть распаковщик и `.rar`, и `.7z` (7-Zip / unrar / bsdtar); в `ok` не входит;
- `ok` = (LibreOffice или MS Word) и кэш НПА и модель отвечает. Стенд сознательно без модели (только правила и НПА) —
  `REVISER_NO_LLM=1` в `.env`, тогда `ok` не требует `llm`;
- `version` — `REVISER_VERSION` (`docker build --build-arg REVISER_VERSION=$(git rev-parse --short HEAD) .`), иначе `dev`.

Ключ модели в ответ и логи не попадает.

## Что смонтировано

| В контейнере | С хоста | Зачем |
| --- | --- | --- |
| `/app/cache` | `./cache` | SQLite-кэш статусов НПА. Прогреть до защиты: `python -m reviser run data/demo --out out/warm` |
| `/app/data/demo` | `./data/demo` | пакет для кнопки «Демо» |
| `/app/data/app` | `./data/app` | пакеты, проверки, решения (SQLite и файлы); чистится по сроку, см. ниже |
| `/app/logs` | `./logs` | журнал `reviser.log` (JSON-строки, без текста документов) |

Ключ RouterAI передаётся только через `.env`; в образ и в git он не попадает.

## Если на защите нет сети

1. Кэш НПА прогрет заранее — статусы берутся из него.
2. Без LLM: в интерфейсе включить экстрактор на правилах (или `python -m reviser run … --no-llm`).
3. Запасное видео демо (ZAKUP-35).

## Смоук-тест перед защитой (ZAKUP-100)

`scripts/smoke.py` прогоняет пакет через API стенда до Word: health → проверка → замечания → отчёт и рецензии.
Нужны только `httpx` и `python-docx` (pytest не нужен), запускать можно с любой машины, откуда виден стенд.

```bash
python scripts/smoke.py --url http://localhost:8000              # «Хета» из data/demo, с моделью из .env
python scripts/smoke.py --url http://localhost:8000 --no-llm     # без модели: только правила и НПА
python scripts/smoke.py --dir путь/к/пакету --no-llm             # свой пакет через POST /api/jobs
python scripts/smoke.py --files a.docx b.docx --gold --no-llm    # свой пакет + сверка с эталоном case1
```

Шаги и что считается **ЗЕЛЁНЫМ** (код выхода 0; любой не прошедший шаг — **КРАСНЫЙ**, код 1, с причиной):

1. `GET /api/health` (нет ручки — `/api/config`) отвечает. Печатаются поля health (ключа в ответе нет).
   Без `--no-llm` модель должна отвечать (`llm=true`); облачная модель (`llm_local=false`) — строка-напоминание
   о решении 10.12, не ошибка. С `--no-llm` `ok=false` из-за модели — не ошибка.
   Нет LibreOffice, 7-Zip или кэша НПА — предупреждение (`.doc` котельной без таблиц, `.rar`/`.7z` не примутся,
   без сети нет статусов НПА).
2. `POST /api/demo` (или `/api/jobs` с `--files`/`--dir`) → `job_id`; `GET /api/jobs/{id}` раз в 2 с, пока
   `stage=done` (не `failed`) и не дольше 5 минут (`--timeout`). Нет пакета на сервере — «положите пакет в data/demo».
3. В `result.findings` есть противоречия в числах (`arithmetic`, `value_mismatch`, `threshold_mismatch`,
   `unit_mismatch`). Для «Хеты» и с `--gold` найдены **все** обязательные ошибки `data/gold/case1.json`
   (`required: true`) — тем же сопоставлением по типу и цитатам, что `tests/e2e/test_case1.py`.
4. `report.docx` открывается python-docx; в `review.zip` каждый `.docx` открывается, комментарии
   (`word/comments.xml`) есть хотя бы в одном (файл без замечаний — предупреждение).

Сетевые ошибки и таймауты — КРАСНЫЙ с понятной причиной, без трейсбека. Тест скрипта без сети —
`tests/test_smoke.py` (TestClient, синтетический пакет из цитат эталона).

## Журнал и очистка старых пакетов (ZAKUP-102)

### Где журнал

`logs/reviser.log` в корне репозитория (в Docker — `./logs` на хосте, том `/app/logs`); каталог меняется
переменной `REVISER_LOG_DIR`. Ротация: 10 МБ × 5 файлов (`reviser.log.1` … `.5`), больше 60 МБ не займёт.
Одна строка — один JSON (`reviser/logs.py`), поля `time, level, job_id, stage, seconds, cost` есть всегда:

```json
{"time": "2026-12-09T18:26:29+07:00", "level": "INFO", "job_id": "e94dba433cb2", "stage": "queued", "seconds": null, "cost": null, "msg": "проверка поставлена в очередь", "logger": "reviser.packages", "package_id": "9c96e34b1bb1", "mode": "quick", "files": [".docx, 36 КБ", ".docx, 36 КБ"]}
{"time": "2026-12-09T18:26:30+07:00", "level": "INFO", "job_id": "e94dba433cb2", "stage": "done", "seconds": 1.12, "cost": 0.0, "msg": "проверка готова", "logger": "reviser.packages", "package_id": "9c96e34b1bb1", "findings": 5}
```

Что пишется: старт сервера (версия, модель, локальная ли), загрузка пакета, начало и конец каждого этапа
(`ingest → extract → check → fixes → report`) с секундами, итог проверки (секунды, стоимость, число замечаний),
откат извлечения на правила, ошибки (тип исключения и трейсбек вида `reviser/packages.py:204 work`), очистка.

Чего в журнале **нет** (проверяет `tests/test_logs.py` на синтетическом пакете):
- текста документов — ни абзацев, ни цитат, ни правок, ни названия пакета и заказчика (только id и числа);
- имён файлов заказчика — только расширение и размер: `.docx, 123 КБ`; пути в текстах ошибок заменяются так же;
- ключа API (`ROUTERAI_API_KEY`) и Bearer-токенов — `***`;
- сообщений длиннее 300 символов — обрезаются; в трейсбеке нет строк исходника и локальных переменных.

Access-лог uvicorn (`docker compose logs`) не пишет имя файла из URL: `/api/jobs/{id}/review/*.docx`,
параметры `file=` и `q=` — `***`. Журнал событий пакета в SQLite (история на экране пакета) хранит имена
файлов — это данные пакета, они удаляются вместе с ним.

### Очистка старых пакетов

Пакет старше N дней (по последнему из: изменение пакета, старт и конец последней проверки) удаляется целиком,
как кнопкой «Удалить»: записи в SQLite (пакет, проверки, решения, журнал) и папка `data/app/packages/{id}`.
Пакеты с идущей проверкой не трогаются. Папки без записи в БД (после сбоя) — по дате изменения.

```bash
python scripts/cleanup.py --dry-run             # что удалится и сколько места освободится, ничего не удаляет
python scripts/cleanup.py --days 7              # удалить; печатает «Удалено пакетов …: 3; освобождено 12,4 МБ»
python scripts/cleanup.py --data-dir /путь/к/data/app
docker compose exec reviser python scripts/cleanup.py --dry-run
```

Можно запускать при работающем сервере. По расписанию:
- Linux, cron (каждую ночь в 03:00):
  `0 3 * * * cd /opt/zakupki && docker compose exec -T reviser python scripts/cleanup.py --days 7 >> logs/cleanup.txt 2>&1`
- Windows, Планировщик заданий:
  `schtasks /Create /SC DAILY /ST 03:00 /TN "Ревизор — очистка" /TR "cmd /c cd /d C:\zakupki && .venv\Scripts\python.exe scripts\cleanup.py --days 7"`

### Автоочистка в сервере — `REVISER_RETENTION_DAYS`

Сервер сам удаляет пакеты старше `REVISER_RETENTION_DAYS` дней: при старте и затем раз в сутки (тот же код,
что `scripts/cleanup.py`, итог — строка `stage: "cleanup"` в журнале). Решение:
- **без Docker** (разработка, ноутбук) — по умолчанию **выключено**: переменная не задана или `0`;
- **в Docker (стенд у заказчика)** — `docker-compose.yml` задаёт **7 дней**, чтобы документы заказчика не копились;
  поменять — `REVISER_RETENTION_DAYS=30` в `.env`, выключить — `REVISER_RETENTION_DAYS=0`.

Перед демо на стенде с давними пакетами проверьте `python scripts/cleanup.py --dry-run`: после перезапуска
контейнера они будут удалены.

## CI

`.github/workflows/ci.yml` на каждый push в `main` и на pull request:
- тесты солвера (4 обязательных противоречия, без LLM и сети);
- схема `contracts/schema.json` совпадает с кодом;
- образ Docker собирается.
