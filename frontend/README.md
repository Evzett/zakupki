# Фронтенд

Владелец: **Егор** (ZAKUP-25, 26, 27). Макет — `docs/design.md` (Figma).

Сейчас рабочий интерфейс — один файл `reviser/static/index.html`, его отдаёт API на `/`.
Если переходим на React + Vite + TypeScript, проект живёт здесь:

```text
frontend/
  src/api/        клиент к /api/jobs, типы из contracts/schema.json
  src/screens/    Загрузка, Проверка идёт, Проверка пакета (подсветка в документе), Результаты
  src/components/ карточка замечания, подсветка, список файлов, таблица НПА
```

Сборка (`npm run build`) кладёт статику в `reviser/static/`, чтобы стенд оставался одним контейнером.
