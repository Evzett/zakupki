"""Выгрузка пакетов закупок из ЕИС (zakupki.gov.ru) и статистика ошибок по ним.

    python -m reviser.eis search  --query "котельная" --from 01.01.2026 --to 30.11.2026 --pages 20
    python -m reviser.eis download [--limit 500]
    python -m reviser.eis import   путь/к/папке   # пакеты, скачанные вручную: одна папка = одна закупка
    python -m reviser.eis check    [--llm] [--budget-rub 300] [--limit 100]
    python -m reviser.eis stats    # data/eis/stats.json и stats.md

Данные лежат в data/eis/ (в git не попадают): eis.sqlite — каталог, packages/<номер>/ — файлы,
runs/<номер>/ — результат проверки.
"""
