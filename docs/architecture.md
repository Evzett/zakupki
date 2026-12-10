# Архитектура ИИ-ревизора

10.12.2026. Задача Jira: ZAKUP-76. Подробности по модулям — README, раздел «Конвейер».

## 1. Конвейер проверки пакета

Главный принцип: **модель только извлекает требования, решает солвер.** Каждое замечание можно проверить по цитатам и расчёту.

```mermaid
flowchart LR
    U["Пакет заказчика<br/>DOCX · DOC · RTF · PDF · ZIP/RAR/7z"] --> UP["uploads.py<br/>распаковка, лимиты,<br/>«что прочитаем»"]
    UP --> IN["ingest.py<br/>разбор в абзацы и ячейки таблиц;<br/>.doc/.rtf → DOCX (LibreOffice или MS Word)"]
    IN --> NO["normalize.py<br/>«20 (двадцати) дней» → «20 дней»"]
    NO --> PF["extract/prefilter<br/>в модель — только фрагменты<br/>с числами и сроками"]
    PF --> LLM["extract/llm.py<br/>модель через RouterAI<br/>(в прототипе — облако)"]
    PF --> RU["extract/rules.py<br/>правила — запасной путь<br/>без модели"]
    NO --> NR["extract/norms.py<br/>ссылки на ГОСТ, СП, СНиП, ФЗ"]
    LLM --> SV["checkers/solver<br/>разные значения и пороги,<br/>арифметика, виды дней"]
    RU --> SV
    NO --> VG["checkers/vague, xrefs<br/>размытые формулировки,<br/>битые ссылки"]
    NR --> NS["checkers/norms_status<br/>standartgost.ru + кэш SQLite"]
    SV --> F["Замечания<br/>с цитатами, основанием<br/>(44-ФЗ, ФАС) и правкой"]
    VG --> F
    NS --> F
    F --> RP["report.py<br/>Word в режиме рецензирования<br/>+ сводка DOCX/PDF"]
    F --> API["API (FastAPI)<br/>packages.py, views.py"]
    API --> UI["Интерфейс (React)<br/>/mvp"]
    RP --> UI
```

Что работает **без сети**: разбор, правила, солвер, формулировки, ссылки, отчёт; статус НПА — из кэша. Без модели теряется только извлечение требований моделью — его подменяют правила.

## 2. Схема развёртывания

```mermaid
flowchart TB
    subgraph PC["Ноутбук / сервер (docker compose)"]
        FE["Интерфейс<br/>React, :5173 / раздаётся API"]
        BE["API ревизора<br/>FastAPI, :8000"]
        DB[("SQLite<br/>data/app/reviser.sqlite<br/>пакеты, решения, журнал")]
        FS[("Файлы пакетов<br/>data/app/packages")]
        NC[("Кэш НПА<br/>cache/norms.sqlite")]
        LO["LibreOffice / MS Word<br/>.doc → .docx"]
        ZIP["7-Zip<br/>RAR, 7z"]
        FE --> BE
        BE --> DB
        BE --> FS
        BE --> NC
        BE --> LO
        BE --> ZIP
    end
    BE -- "HTTPS, ключ в .env" --> RA["RouterAI<br/>модель извлечения<br/>(прототип)"]
    BE -- "HTTPS" --> SG["standartgost.ru<br/>статусы ГОСТ / СП"]
    BE -. "следующий шаг" .-> OL["Ollama в контуре заказчика<br/>локальная модель + bge-m3"]
```

- **Сейчас (прототип, решение 10.12):** модель — облачная через RouterAI; ключ только в `.env`, в git не попадает.
- **Для заказчика (роадмап):** АГЗ требует, чтобы тексты ТЗ не покидали контур. Модель меняется одной настройкой `ROUTERAI_BASE_URL` на локальную Ollama (профиль `local` в `docker-compose.yml`); по бенчмарку локальные Gemma 4 26B и Ministral 14B находят те же 4 из 4 противоречий.
- Журнал (`logs/reviser.log`) пишется без текста документов; старые пакеты удаляются по сроку `REVISER_RETENTION_DAYS`.
