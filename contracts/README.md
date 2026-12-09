# Контракт API

`schema.json` — JSON Schema моделей из `reviser/contracts.py` (Segment, Requirement, NormRef, Finding, JobResult).
Источник правды — Python-код; файл генерируется:

```bash
python -m reviser.contracts > contracts/schema.json
```

CI падает, если схема в репозитории разошлась с кодом. Фронтенд генерирует из неё типы TypeScript
(`npx json-schema-to-typescript`).
