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

## Дальше

- Экраны 03–08 и вкладки пакета.
- Отдавать сборку из FastAPI. Сейчас `reviser/static/index.html` — рабочий интерфейс стенда, поэтому сборка
  туда не пишется. Когда экранов хватит, чтобы его заменить: `build.outDir` → `../reviser/static` и в `reviser/api.py`
  отдавать `index.html` на все пути, которые не `/api` (маршруты SPA).
