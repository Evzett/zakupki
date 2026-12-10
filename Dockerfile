# ИИ-ревизор ТЗ: API + встроенный интерфейс на :8000
FROM python:3.12-slim

# LibreOffice (без GUI) — конвертация .doc -> .docx с таблицами; antiword — запасной путь; шрифты для PDF/DOCX;
# 7zip — архивы .7z, libarchive-tools (bsdtar) — .rar: в 7zip из Debian кодека RAR нет (ZAKUP-120)
RUN apt-get update \
 && apt-get install -y --no-install-recommends libreoffice-writer-nogui antiword fonts-dejavu-core fonts-liberation \
    7zip libarchive-tools \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY reviser/ reviser/
COPY contracts/ contracts/
# справочник обоснований (статьи 44-ФЗ, решения ФАС) и типовые ТЗ — для карточек замечаний и сверки
COPY data/sources.json data/sources.json
COPY data/etalons/ data/etalons/
# очистка старых пакетов: docker compose exec reviser python scripts/cleanup.py --dry-run (ZAKUP-102)
COPY scripts/cleanup.py scripts/cleanup.py

# версия для GET /api/health: docker build --build-arg REVISER_VERSION=$(git rev-parse --short HEAD) .
ARG REVISER_VERSION=dev
ENV PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8 REVISER_VERSION=$REVISER_VERSION
EXPOSE 8000
# живость процесса: ?live=1 не ходит к модели и не смотрит кэш — контейнер не «болеет», пока Ollama поднимается
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health?live=1', timeout=4)"
CMD ["python", "-m", "reviser", "serve"]
