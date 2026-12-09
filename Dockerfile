FROM python:3.12-slim

# LibreOffice: .doc -> .docx (координаты таблиц и рецензия Word); шрифты — для кириллицы
RUN apt-get update \
 && apt-get install -y --no-install-recommends libreoffice-writer fonts-liberation fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY reviser ./reviser

ENV PYTHONUNBUFFERED=1 REVISER_CACHE=/app/cache REVISER_DEMO_DIR=/demo
EXPOSE 8000
CMD ["python", "-m", "reviser", "serve"]
