# ИИ-ревизор пакета ТЗ (44-ФЗ)

Загружаем пакет ТЗ (DOCX, DOC, PDF) и получаем:

- карточки противоречий между файлами: две цитаты и расчёт;
- статус всех упомянутых НПА;
- исходные .docx с настоящими комментариями Word;
- сводный отчёт.

LLM только извлекает требования с цитатой. Сравнивает и считает детерминированный солвер.

## Запуск

```bash
python -m venv .venv && .venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env        # вписать ROUTERAI_API_KEY; .env в git не попадает

python -m reviser run "путь/к/пакету" --out out/case1                 # LLM (модель из .env)
python -m reviser run "путь/к/пакету" --out out/case1 --no-llm        # офлайн, экстрактор на правилах
python -m reviser serve                                               # API на :8000 для фронта
python -m pytest -q tests                                             # 4 обязательных противоречия без LLM
python -m bench.run_bench --rules --models anthropic/claude-haiku-5.5 --repeats 3
```

Для .doc нужен **LibreOffice** (`soffice` в PATH): он даёт координаты таблиц и Word-рецензию.
Без LibreOffice .doc читается через antiword: только текст, без рецензии.

## Конвейер

```text
ingest.py          DOCX/DOC/PDF -> Segment (файл, раздел, абзац или ячейка таблицы, текст)
extract/prefilter  в LLM — только сегменты с «число + единица/срок»
extract/llm.py     OpenAI-совместимый API (RouterAI) -> Requirement JSON (object, parameter, operator,
                   value, unit, multiplier, aggregate, quote); пачки по 12 сегментов, параллельно
extract/rules.py   офлайн-экстрактор на правилах (запасной путь и нижняя планка бенчмарка)
extract/norms.py   regex НПА: ГОСТ, ГОСТ Р, СП, СНиП, СанПиН, СО, ПУЭ, ФЗ, ПП РФ + неполные обозначения
extract/embed.py   bge-m3 через тот же API — группировка «об одном и том же»
checkers/solver    арифметика (N × на единицу vs сумма), разные пороги, разные значения,
                   календарные vs рабочие дни; единицы: кВт/МВт/Гкал/ч, м3/сут, мм/м, кПа/кН/м2, дни/мес/лет
checkers/norms_status  standartgost.ru по полям карточки (дата введения, завершение срока действия,
                   «заменён на») + SQLite-кэш; формальные проверки обозначений
report.py          комментарии Word (python-docx 1.2, add_comment) на обеих сторонах + report.docx
api.py             FastAPI: POST /api/jobs, GET /api/jobs/{id}, /report.docx, /review.zip
contracts.py       единый контракт; python -m reviser.contracts -> JSON Schema
```

## Что уже найдено в пакете кейса «Хета»

- **СП 53-101-98 отменён:** срок действия до 01.07.2013 по standartgost.ru. При этом в том же перечне
  есть ГОСТ 23118-2019.
- **СП 131.13330.2025 и СП 3.13130.2026 на standartgost.ru не найдены:** проверить, существуют ли такие
  редакции.
- **Сроки гарантийного ремонта в разных единицах:** котельная — 20 календарных дней, ЛОС — 14 рабочих дней.
- **Разный гарантийный срок:** котельная — 24 месяца, ЛОС — не менее 5 лет.
