def pytest_configure(config):
    config.addinivalue_line('markers', 'e2e: пакет через API по эталону data/gold/case1.json (ZAKUP-28)')
