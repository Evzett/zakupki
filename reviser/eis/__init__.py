"""Выгрузка пакетов закупок из ЕИС (zakupki.gov.ru) и статистика ошибок по ним.

    python -m reviser.eis search  --query "котельная" --from 01.01.2026 --to 30.11.2026 --pages 20
    python -m reviser.eis ftp --region Krasnojarskij_kraj --from 01.01.2025   # XML-извещения с FTP (если открыт)
    python -m reviser.eis xml путь/к/архивам   # XML/ZIP извещений, полученные заранее
    python -m reviser.eis estimate [--files 100000]   # место на диске
    python -m reviser.eis download [--limit 500]       # продолжает с места обрыва; журнал в data/eis/logs/
    python -m reviser.eis report                       # скачано / ошибки / пропущено по каталогу
    python -m reviser.eis import   путь/к/папке   # пакеты, скачанные вручную: одна папка = одна закупка
    python -m reviser.eis check    [--llm] [--budget-rub 300] [--limit 100]
    python -m reviser.eis stats    # data/eis/stats.json и stats.md

Данные лежат в data/eis/ (в git не попадают): eis.sqlite — каталог, packages/<номер>/ — файлы,
runs/<номер>/ — результат проверки, logs/ — журналы скачивания, ftp/ — архивы XML.
"""
