# Фронтенд

Владелец: **Егор** (ZAKUP-25, 26, 27). Макет — Figma «ИИ-ревизор ТЗ — интерфейс» (`docs/design.md`).

React 19 + TypeScript + Vite + Tailwind CSS 4 + shadcn/ui (Radix). Данные — TanStack Query, маршруты — React Router.

## Что готово

| Экран макета | Адрес | Что работает |
| --- | --- | --- |
| **01 Пакеты** | `/packages` | карточки-итоги (стрелка ставит фильтр), поиск, фильтры статус / заказчик / период / объект — всё в адресной строке; таблица, прогресс проверки, автообновление, пока что-то проверяется |
| **02 Пакет — документ** | `/packages/:id` | файлы пакета, текст с подсветкой (красная — ошибка, фиолетовая — проверить), карточка замечания: «что написано» со ссылками на место в другом файле, «как исправить», «Внести правку в Word» / «Это не ошибка» с причиной, «Отменить»; «Вернуть заказчику», «Скачать Word с замечаниями». Открытый файл и замечание — в адресе (`?file=…&f=F1`), ссылкой можно поделиться |

Остальные пункты меню и вкладки пакета (расхождения, типовое ТЗ, НПА, отчёт) — заглушки.

## Запуск

```bash
cd frontend
npm install

npm run dev:mock   # демо-данные из макета, без бэкенда (в углу плашка «демо-данные»)
npm run dev        # с бэкендом: /api проксируется на http://localhost:8000 (python -m reviser serve)
                   # другой адрес API: REVISER_API=http://host:8000 npm run dev
npm run build      # проверка типов + сборка в frontend/dist
npm run lint
```

## Устройство

```text
src/
  api/          types.ts — ответы reviser/packages.py и views.py; client.ts — fetch к /api;
                mock.ts — демо-данные (VITE_MOCK=1); queries.ts — хуки TanStack Query
  screens/      PackagesScreen (01), PackageScreen (02), PlaceholderScreen
  components/
    layout/     AppLayout, Sidebar
    packages/   KpiCard, FilterSelect, PackagesTable
    package/    FilesList, DocumentView, FindingsPanel, FindingDetail
    ui/         компоненты shadcn (button и select дополнены вариантами из макета)
    icons.ts    иконки из Figma (src/assets/icons, цвет — currentColor)
  lib/          format.ts — склонения, даты, подписи; findings.ts — счётчики замечаний
  index.css     тема: палитра v5 макета в переменных shadcn, шрифты Manrope и Golos Text (локально, без CDN)
```

## Мок-сервер

Пока настоящий бэкенд не поднят (нет модели, нет LibreOffice), фронт можно вести против мока — те же пути и формат
ответов, что у `reviser/api.py` и в ТЗ (`docs/backend-spec.md`, 4.1–4.9), без конвейера и базы (ZAKUP-98).

```bash
python -m uvicorn reviser.mock_api:app --port 8001
cd frontend && REVISER_API=http://localhost:8001 npm run dev   # фронт против мока через прокси Vite
# адрес API: http://localhost:8001/api/…   схема: http://localhost:8001/docs
curl "http://localhost:8001/api/packages?status=has_errors"
```

- CORS открыт для всех источников — dev-сервер Vite (`localhost:5173`) ходит напрямую.
- Экран 01: 5 пакетов (Хета, Дудинка, Хатанга, Диксон, Караул) с разными статусами; фильтры `status` (через запятую),
  `customer`, `object`, `period`, `q`, `sort`, `page` работают по-настоящему.
- Вкладки 02–06 у всех пакетов — один записанный пакет «Хета» (синтетический, 3 файла, 8 замечаний, 4 НПА).
- «Это не ошибка» / «Внести правку в Word» (`POST /api/jobs/{id}/findings/{fid}/decision`) меняют решение и
  пересчитывают `counts` и `status` пакета.
- `POST /api/packages` отвечает примером из ТЗ — 6 файлов (4 «прочитаем», 2 «скан»); `POST …/check` запускает
  «проверку»: шаг в `GET /api/jobs/{id}` продвигается каждые 2 с, через 8 с `stage=done`. У «Дудинки» проверка
  начинается с первого запроса её `job_id`.
- Состояние в памяти: перезапуск мока возвращает всё к исходному.
- `GET /api/jobs/{id}/etalon` (экран 04) — данные собраны вручную: в настоящем API этой ручки пока нет (ZAKUP-94).
  Word и ZIP — заглушки.

**Данные** — `data/mock/*.json`, по файлу на ручку. Они записаны из ответов настоящего API на синтетическом пакете,
поэтому формат совпадает с бэкендом. После изменений в API перезапишите их:

```bash
python scripts/record_mock.py        # без модели и сети, ~2 с
python -m pytest -q tests/test_mock_api.py
```

Тест `tests/test_mock_api.py` сверяет, что пути мока совпадают с путями настоящего API и ТЗ: если Артём добавил
ручку, а в моке её нет, — тест упадёт.

## Дальше

- Экраны 03–08 и вкладки пакета.
- Отдавать сборку из FastAPI. Сейчас `reviser/static/index.html` — рабочий интерфейс стенда, поэтому сборка
  туда не пишется. Когда экранов хватит, чтобы его заменить: `build.outDir` → `../reviser/static` и в `reviser/api.py`
  отдавать `index.html` на все пути, которые не `/api` (маршруты SPA).
