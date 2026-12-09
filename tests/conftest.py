"""Общие настройки тестов: база пакетов, файлы и журнал — во временной папке, не в data/app и logs/ репозитория."""
import os
import tempfile

os.environ.setdefault('REVISER_DATA_DIR', tempfile.mkdtemp(prefix='reviser_test_'))
os.environ.setdefault('REVISER_LOG_DIR', tempfile.mkdtemp(prefix='reviser_logs_'))   # журнал — не в logs/ репозитория
