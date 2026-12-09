"""Общие настройки тестов: база пакетов и файлы — во временной папке, не в data/app репозитория."""
import os
import tempfile

os.environ.setdefault('REVISER_DATA_DIR', tempfile.mkdtemp(prefix='reviser_test_'))
