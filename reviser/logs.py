"""Журнал сервера (ZAKUP-102): JSON-строки в logs/reviser.log, ротация 10 МБ × 5, без текста документов.

Одна строка — один JSON-объект с полями time, level, job_id, stage, seconds, cost (нет значения — null), а также
msg, logger и по необходимости package_id, files, exc. Пример:

    {"time": "2026-12-09T14:03:12+03:00", "level": "INFO", "job_id": "3f9c1a2b7d4e", "stage": "done",
     "seconds": 12.4, "cost": 0.0, "msg": "проверка готова", "logger": "reviser.packages",
     "package_id": "a1b2c3d4e5f6", "findings": 7}

Что в журнал НЕ попадает (фильтр Sanitize на обработчике — страховка, основное правило — не передавать):
- текст сегментов, цитаты, правки, название пакета и заказчик — в коде логируются только идентификаторы и числа;
- имена файлов заказчика — только «.docx, 123 КБ» (safe_file); пути с именами внутри сообщений и исключений
  заменяются на расширение;
- ключ API (config.LLM_API_KEY, если не 'local'/пустой) и Bearer-токены — «***»;
- сообщение длиннее 300 символов обрезается; исключение — тип и обезличенное сообщение, трейсбек — только
  «файл кода:строка функция», без строк исходника и локальных переменных.

Каталог — REVISER_LOG_DIR (по умолчанию logs/ в корне репозитория, в Docker — /app/logs).
Access-лог uvicorn: имя файла в URL (/api/jobs/{id}/review/{name}, …/files/{name}) и параметры q, file
маскируются фильтром MaskAccess.
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import re
import traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote

from . import config

MAX_MSG = 300
MAX_BYTES = 10 * 2**20
BACKUPS = 5
FIELDS = ('job_id', 'stage', 'seconds', 'cost')
LOGGERS = ('reviser', 'uvicorn.access', 'uvicorn.error')

# расширения, по которым в тексте узнаём имя файла заказчика
EXT = r'(?:docx|doc|pdf|rtf|odt|xlsx|xls|zip|rar|7z|txt|xml|dwg)'
_QUOTED_PATH = re.compile(r"""(['"«])([^'"«»\n]{0,400}?\.""" + EXT + r""")(['"»])""", re.I)
_ABS_PATH = re.compile(r'(?:[A-Za-z]:[\\/]|/)[^\'"«»\n]{0,400}?\.' + EXT + r'\b', re.I)
_BARE_NAME = re.compile(r'[^\s\'"«»/\\:]{1,200}\.' + EXT + r'\b', re.I)
_QUOTED_TEXT = re.compile(r"""(['"«])([^'"«»\n]{20,})(['"»])""")
_BEARER = re.compile(r'(Bearer\s+)[A-Za-z0-9._~+/=\-]+', re.I)
_SK = re.compile(r'\bsk-[A-Za-z0-9_\-]{8,}')


def log_dir() -> Path:
    return Path(os.environ.get('REVISER_LOG_DIR') or config.ROOT / 'logs')


def ctx(job_id: str | None = None, stage: str | None = None, seconds: float | None = None,
        cost: float | None = None, **more) -> dict:
    """extra для logger.info(...): logger.info('этап', extra=ctx(jid, 'ingest', seconds=1.2))."""
    return {'ctx': {'job_id': job_id, 'stage': stage, 'seconds': seconds, 'cost': cost, **more}}


def safe_file(path, size: int | None = None) -> str:
    """Файл заказчика для журнала: «.docx, 123 КБ» — без имени. Размер — с диска, если файл есть."""
    p = Path(str(path))
    ext = p.suffix.lower() if p.suffix and len(p.suffix) <= 6 else 'без расширения'
    if size is None:
        try:
            size = p.stat().st_size if p.is_file() else None
        except (OSError, ValueError):
            size = None
    if size is None:
        return ext
    if size >= 2**20:
        mb = f'{round(size / 2**20, 1):g}'.replace('.', ',')
        return f'{ext}, {mb} МБ'
    return f'{ext}, {max(1, round(size / 1024))} КБ'


def redact_secrets(text: str) -> str:
    key = config.LLM_API_KEY or ''
    if key and key != 'local' and len(key) >= 4:
        text = text.replace(key, '***')
    text = _BEARER.sub(r'\1***', text)
    return _SK.sub('***', text)


def redact_paths(text: str) -> str:
    """Пути и имена файлов заказчика в тексте → «.docx» (в кавычках и абсолютные — целиком, с папками)."""
    text = _QUOTED_PATH.sub(lambda m: m.group(1) + safe_file(m.group(2)) + m.group(3), text)
    text = _ABS_PATH.sub(lambda m: safe_file(m.group(0)), text)
    return _BARE_NAME.sub(lambda m: Path(m.group(0)).suffix.lower(), text)


def redact(text: str, limit: int = MAX_MSG, full: bool = True) -> str:
    """Ключ; при full ещё пути с именами файлов и длинные цитаты в кавычках; длиннее limit — обрезка с «…»."""
    text = redact_secrets(str(text))
    if full:
        text = redact_paths(text)
        text = _QUOTED_TEXT.sub(lambda m: m.group(1) + '…' + m.group(3), text)
    return text if len(text) <= limit else text[:limit - 1] + '…'


def safe_exc(exc: BaseException) -> str:
    """«ТипИсключения: обезличенное сообщение» — для журнала (и для текста ошибки, если он уходит наружу)."""
    msg = redact(str(exc), 200)
    return f'{type(exc).__name__}: {msg}' if msg else type(exc).__name__


def _code_path(filename: str) -> str:
    p = Path(filename)
    try:
        return p.resolve().relative_to(config.ROOT).as_posix()
    except (ValueError, OSError):
        pass
    parts = p.parts
    if 'site-packages' in parts:
        return '/'.join(parts[parts.index('site-packages') + 1:])
    return p.name


def code_traceback(exc: BaseException, frames: int = 15) -> list[str]:
    """Трейсбек без строк исходника и локальных переменных: только «reviser/x.py:12 func»."""
    return [f'{_code_path(fs.filename)}:{fs.lineno} {fs.name}'
            for fs in traceback.extract_tb(exc.__traceback__)[-frames:]]


class Sanitize(logging.Filter):
    """На обработчике: всё, что уходит в файл, проходит через redact; сообщение ≤ 300 символов."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001 — кривые args не должны ронять приложение
            msg = str(record.msg)
        # строку запроса uvicorn уже замаскировал MaskAccess: не выкидываем её как «цитату» или «путь»
        record.msg, record.args = redact(msg, full=record.name != 'uvicorn.access'), ()
        if isinstance(getattr(record, 'ctx', None), dict):
            record.ctx = {k: _clean(v) for k, v in record.ctx.items()}
        return True


def _clean(v):
    if isinstance(v, str):
        return redact(v, 200)
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v[:50]]
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in list(v.items())[:50]}
    if v is None or isinstance(v, (int, float, bool)):
        return v
    return redact(str(v), 200)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        c = getattr(record, 'ctx', None) or {}
        out = {'time': datetime.fromtimestamp(record.created).astimezone().isoformat(timespec='seconds'),
               'level': record.levelname}
        for k in FIELDS:
            out[k] = c.get(k)
        out['msg'] = record.msg if isinstance(record.msg, str) else redact(str(record.msg))
        out['logger'] = record.name
        out.update({k: v for k, v in c.items() if k not in FIELDS and v is not None})
        if record.exc_info and record.exc_info[1] is not None:
            exc = record.exc_info[1]
            out['exc'] = safe_exc(exc)
            out['traceback'] = code_traceback(exc)
        return json.dumps(out, ensure_ascii=False, default=str)


_NAME_IN_URL = re.compile(r'(/(?:review|files)/)([^/?#]+)')
_QUERY = re.compile(r'([?&](?:q|file|name)=)[^&#\s]*')


def mask_url(path: str) -> str:
    """/api/jobs/1/review/Описание.docx?file=X → /api/jobs/1/review/*.docx?file=***"""
    path = _NAME_IN_URL.sub(lambda m: m.group(1) + '*' + Path(unquote(m.group(2))).suffix.lower(), path)
    return _QUERY.sub(r'\1***', path)


class MaskAccess(logging.Filter):
    """uvicorn.access: args = (client, method, full_path, http_version, status) — маскируем full_path."""

    def filter(self, record: logging.LogRecord) -> bool:
        a = record.args
        if isinstance(a, tuple) and len(a) >= 3 and isinstance(a[2], str):
            record.args = (*a[:2], mask_url(a[2]), *a[3:])
        elif isinstance(record.msg, str) and not a:
            record.msg = mask_url(record.msg)
        return True


_HANDLER: logging.Handler | None = None


def setup(directory: Path | str | None = None) -> Path:
    """Подключить файл журнала (идемпотентно; другой каталог — переключить). Возвращает путь к файлу."""
    global _HANDLER
    d = Path(directory) if directory else log_dir()
    path = d / 'reviser.log'
    if _HANDLER is not None and Path(_HANDLER.baseFilename) == path.resolve():
        return path
    d.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding='utf-8')
    h.setFormatter(JsonFormatter())
    h.addFilter(Sanitize())
    for name in LOGGERS:
        lg = logging.getLogger(name)
        if _HANDLER is not None:
            lg.removeHandler(_HANDLER)
        lg.addHandler(h)
    if _HANDLER is not None:
        _HANDLER.close()
    _HANDLER = h
    root = logging.getLogger('reviser')
    root.setLevel(logging.INFO)
    root.propagate = False                      # в общий root не уходит: только в наш файл
    acc = logging.getLogger('uvicorn.access')
    if not any(isinstance(f, MaskAccess) for f in acc.filters):
        acc.addFilter(MaskAccess())
    return path
