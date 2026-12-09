# Задачи Антона (DevOps)

Обновлено 09.12.2026. Каждая задача — с готовым запросом для ИИ-ассистента (Claude Code, Cursor): скопируйте
блок «Запрос» целиком. После каждой задачи — команды проверки. Если проверка не проходит, вставьте вывод
ошибки ассистенту и попросите исправить.

**Общие правила для всех задач**
- Перед работой: `git pull --rebase`. Коммит — маленький, на одну задачу, в сообщении номер задачи Jira.
- Файлы заказчика («Хета»), `.env`, `data/eis/`, `data/app/`, `models/` в git не кладём.
- Ключ RouterAI не печатаем и не коммитим. Тексты ТЗ в облачные нейросети не отправляем (требование АГЗ, 09.12).
- Тесты: `.venv/Scripts/python -m pytest -q` — должны остаться зелёными.

## Порядок

| № | Jira | Что | Время |
| --- | --- | --- | --- |
| 1 | ZAKUP-71 | Docker-образ и compose: собрать и проверить | 1 ч |
| 2 | ZAKUP-96 | Локальная модель в Ollama, проверка без интернета | 2 ч |
| 3 | ZAKUP-97 | `GET /api/health` | 40 мин |
| 4 | ZAKUP-98 | Мок-API для фронта по ТЗ | 1,5 ч |
| 5 | ZAKUP-99 | Приём файлов: ZIP, лимиты, «что прочитаем» | 2 ч |
| 6 | ZAKUP-100 | Смоук-тест перед защитой: «Хета» через API до Word | 1 ч |
| 7 | ZAKUP-101 | Демо одним кликом на ноутбуке (`start_demo.bat`), без интернета | 1 ч |
| 8 | ZAKUP-102 | Логи без текста документов, автоочистка старых пакетов | 1,5 ч |
| 9 | ZAKUP-82, 88 | ЕИС: загрузка с российского IP и тесты | по остатку |

Готовые запросы для задач 6–8 — в описании задач в Jira.

**Научка (проект NAUC, репозиторий Evzett/nauchka):** NAUC-34 — проверка файла ответа на NaN/Inf перед сдачей
(самое важное: один NaN обнуляет результат), NAUC-35 — сводная таблица прогонов и замер скорости для слайда,
NAUC-36 — воспроизводимость с нуля, NAUC-31 — стенд научки в Docker; аналитика — NAUC-14, 15, 22.
Запросы для ИИ — в описании задач.

---

## 3. ZAKUP-97 — `GET /api/health`

Зачем: на демо и при установке у заказчика сразу видно, что работает модель, LibreOffice, кэш НПА, и что
модель именно локальная.

**Запрос:**
```
В репозитории ИИ-ревизора (FastAPI, файл reviser/api.py) добавь ручку GET /api/health.
Ответ JSON:
{"ok": bool, "model": str, "llm": bool, "llm_local": bool, "embed_model": str,
 "libreoffice": bool, "norms_cache": bool, "version": str}
- model, embed_model — из reviser/config.py (LLM_MODEL) и reviser/extract/embed.py (EMBED_MODEL).
- llm: GET {LLM_BASE_URL}/models с таймаутом 3 с через httpx, true если ответ 200. Ключ из config.LLM_API_KEY
  в заголовок Authorization: Bearer. Ключ нигде не печатать и не возвращать.
- llm_local: true, если хост из LLM_BASE_URL — localhost, 127.0.0.1, имя без точки (имя контейнера, например
  ollama) или частный IP (10.*, 172.16–31.*, 192.168.*). Используй urllib.parse и ipaddress.
- libreoffice: shutil.which('soffice') или shutil.which('libreoffice') не None.
- norms_cache: существует файл cache/norms.sqlite (путь CACHE_DIR из config).
- ok = libreoffice and norms_cache and (llm or нет ключа и режим без модели).
- version: короткий хеш git из переменной окружения REVISER_VERSION, иначе "dev".
Добавь тест tests/test_health.py: llm_local для 'http://ollama:11434/v1' — true, для
'https://routerai.ru/api/v1' — false (вынеси проверку хоста в отдельную функцию is_local_url).
Допиши ручку в докстринг в начале reviser/api.py.
```
**Проверка:**
```
.venv/Scripts/python -m pytest -q tests/test_health.py
.venv/Scripts/python -m uvicorn reviser.api:app --port 8000   # в другом окне:
curl http://localhost:8000/api/health
```
Готово, когда: тест зелёный, в ответе curl нет ключа, при Ollama из ZAKUP-96 `llm_local: true`.

---

## 4. ZAKUP-98 — мок-API для фронта

Зачем: Егор верстает экраны 01–08 сейчас, а настоящие ручки Артём сделает позже. Мок отдаёт ровно те ответы,
что описаны в `docs/backend-spec.md`, — фронт потом переключается на настоящий сервер без переделок.

**Запрос:**
```
Прочитай docs/backend-spec.md (разделы 4.1–4.9). Сделай мок-сервер reviser/mock_api.py на FastAPI,
запуск: python -m uvicorn reviser.mock_api:app --port 8001.
- Те же пути и формат ответов, что в ТЗ: /api/packages (+ summary, filters), /api/packages/{id},
  /api/jobs/{id} (со steps; каждые 2 секунды шаг продвигается, через 8 секунд stage=done),
  /api/jobs/{id}/files, /files/{name}/segments, /findings, /matrix, /etalon, /norms, /report/preview,
  POST /api/packages (возвращает пример с 6 файлами из ТЗ), POST .../check, POST .../decision, POST .../return.
- Данные — из JSON-файлов в data/mock/*.json, по одному на ручку. Тексты пакета «Хета» в мок не копировать
  целиком: возьми примеры из ТЗ и макета (5 пакетов: Хета, Дудинка, Хатанга, Диксон, Караул — как в Figma
  экран 01), цитаты короткие.
- Фильтры в /api/packages работают по-настоящему (status, customer, q) — фильтруй список в памяти.
- POST .../decision меняет decision в памяти и пересчитывает counts и status пакета.
- CORS для всех источников.
- Тест tests/test_mock_api.py через fastapi.testclient: каждая ручка отвечает 200, /api/packages?status=clean
  возвращает только пакеты со status clean.
Добавь в frontend/README.md раздел «Мок-сервер» с командой запуска и адресом.
```
**Проверка:**
```
.venv/Scripts/python -m pytest -q tests/test_mock_api.py
.venv/Scripts/python -m uvicorn reviser.mock_api:app --port 8001
curl "http://localhost:8001/api/packages?status=has_errors"
```
Готово, когда: тест зелёный, Егор открыл фронт против `localhost:8001` и увидел список пакетов.

---

## 5. ZAKUP-99 — приём файлов: ZIP, лимиты, «что прочитаем»

Зачем: экран 07 «Новая проверка» до запуска показывает, какие файлы прочитаем, а какие нет. Артём вызовет
эту функцию из ручки `POST /api/packages`.

**Запрос:**
```
Сделай модуль reviser/uploads.py с функцией
  inspect_upload(paths: list[Path], work_dir: Path) -> list[dict]
Каждый dict: {"name", "size", "readable", "note", "path"}; readable одно из:
  "ok" — .docx или текстовый PDF ("прочитаем");
  "convert" — .doc или .rtf ("старый формат — переведём в DOCX");
  "scan" — PDF, где меньше 200 символов текста на страницу, как MIN_PDF_CHARS_PER_PAGE в reviser/ingest.py
           ("скан — текст не распознать"); текст достаём PyMuPDF (fitz), как в ingest.py;
  "unsupported" — всё остальное ("формат не поддерживается").
ZIP распаковывай в work_dir: имена файлов в cp866 исправляй так же, как в reviser/eis/download.py (функция unpack —
переиспользуй её, не копируй). Вложенные папки разворачивай, служебные (__MACOSX, .DS_Store) пропускай.
Защита:
- имя файла только Path(name).name, никаких ../;
- файл до 50 МБ, пакет до 30 файлов, ZIP после распаковки до 200 МБ — иначе ValueError с понятным русским текстом;
- пустые файлы → unsupported с note "пустой файл".
Тесты tests/test_uploads.py: zip с docx и pdf внутри; файл с именем '../../evil.docx' не выходит из work_dir;
пустой файл; превышение лимита. Тестовые файлы создавай в tmp_path (python-docx для docx, fitz для pdf),
файлы заказчика не используй.
```
**Проверка:**
```
.venv/Scripts/python -m pytest -q tests/test_uploads.py
```
Готово, когда: тесты зелёные, Артём знает про функцию (напишите ему в ZAKUP-95).
