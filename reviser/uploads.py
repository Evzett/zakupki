"""Приём файлов пакета: распаковка архивов, лимиты, безопасные имена и «что прочитаем» для экрана 07 (ZAKUP-99).

Единое место проверки загрузки: `POST /api/packages` и `POST /api/packages/{id}/files` (reviser/packages.py:
accept_files) вызывают отсюда save_uploads / inspect_upload, список файлов пакета — classify.

readable — по содержимому файла, согласованно с reviser/ingest.py (что ingest потом разберёт, то и обещаем):
  ok          — DOCX или текстовый PDF — «прочитаем»;
  convert     — .doc / .rtf — «старый формат — переведём в DOCX» (LibreOffice);
  scan        — PDF без текстового слоя (меньше MIN_PDF_CHARS_PER_PAGE символов на страницу) или DOCX из одних картинок;
  unsupported — всё остальное: чужой формат, пустой, битый, с паролем — с русской причиной в note.
Файлы unsupported в work_dir не кладутся (в ответе есть, молча не выкидываем). Лимиты — UploadLimitError (ValueError):
API отвечает 400 с этим текстом. Архивы (.zip/.rar/.7z) распаковываются reviser/eis/download.py: unpack (cp866,
7z → unrar → bsdtar), в том числе архив в архиве до 3 уровней; лимит распаковки — сумма по всем уровням.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from .eis.download import ArchiveTooBig, unpack
from .ingest import _KIND_RU, Unreadable, _has_images, _kind, find_soffice, have_converter, parse_docx, parse_pdf

DOCS = {'.docx', '.doc', '.pdf', '.rtf', '.odt'}
ARCHIVES = {'.zip', '.rar', '.7z'}
ACCEPTED = DOCS | ARCHIVES
MAX_FILE = 50 * 1024 * 1024        # один файл (и файл внутри архива)
MAX_FILES = 30                     # файлов в пакете после распаковки (считаются те, что прочитаем или покажем)
MAX_UNZIPPED = 200 * 1024 * 1024   # распаковано из всех архивов одной загрузки, по всем уровням вложенности
MAX_ENTRIES = 1000                 # файлов в одном архиве (архив из миллиона пустых файлов — тоже бомба)
MAX_DEPTH = 3                      # архив в архиве — как у загрузчика ЕИС

_OLE_ENCRYPTED = 'EncryptedPackage'.encode('utf-16-le')   # DOCX с паролем — это OLE-контейнер с таким потоком


class UploadLimitError(ValueError):
    """Загрузка не влезает в лимиты; текст — готовое сообщение пользователю."""


def _mb(n: int) -> str:
    return f'{n / 2**20:.0f}' if n >= 2**20 else f'{n / 2**20:.1f}'


def safe_name(name: str) -> str:
    """Только имя файла: без папок, ../, абсолютных путей, управляющих и запрещённых в Windows символов."""
    name = Path(name.replace('\\', '/')).name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')
    if len(name) > 150:
        suf = Path(name).suffix[:10]
        name = name[:150 - len(suf)].rstrip(' .') + suf
    return name or 'file'


def _item(name: str, size: int, readable: str, note: str, **extra) -> dict:
    return {'name': name, 'size': size, 'readable': readable, 'note': note, **extra}


def _docx_state(p: Path, info: dict) -> dict:
    try:
        segs = parse_docx(p)
    except Exception as exc:  # noqa: BLE001
        return {**info, 'readable': 'unsupported',
                'note': f'DOCX повреждён или обрезан — не открывается ({type(exc).__name__})'}
    if segs:
        return {**info, 'readable': 'ok', 'note': 'прочитаем'}
    if _has_images(p):
        return {**info, 'readable': 'scan', 'note': 'в документе только картинки (скан) — текст не распознать'}
    return {**info, 'readable': 'unsupported', 'note': 'пустой документ: текста нет'}


def _pdf_state(p: Path, info: dict) -> dict:
    import pymupdf
    try:
        segs, graphic = parse_pdf(p)
        with pymupdf.open(str(p)) as doc:
            total = doc.page_count
    except Unreadable as exc:
        note = ('PDF защищён паролем — нужен файл без пароля' if 'паролем' in str(exc)
                else 'PDF повреждён или обрезан — текст не извлечь')
        return {**info, 'readable': 'unsupported', 'note': note}
    except Exception:  # noqa: BLE001
        return {**info, 'readable': 'unsupported', 'note': 'PDF не открывается — файл повреждён'}
    if graphic:
        return {**info, 'readable': 'scan', 'note': 'скан или чертёж — текст не распознать', 'pages': total}
    text = len({s.loc.page for s in segs})
    note = 'прочитаем' if text == total else f'прочитаем {text} из {total} стр., остальные — чертежи или сканы'
    return {**info, 'readable': 'ok', 'note': note, 'pages': total}


def classify(p: Path, name: str | None = None) -> dict:
    """Что прочитаем из файла: {name, size, readable, note[, pages]}. Тип — по содержимому, как в ingest."""
    p = Path(p)
    name = name or p.name
    suf, size = Path(name).suffix.lower(), p.stat().st_size
    info = _item(name, size, 'unsupported', '')
    if size == 0:
        return {**info, 'note': 'пустой файл'}
    if suf in ARCHIVES:
        return {**info, 'note': 'архив — распаковываем при загрузке, в проверку идут файлы из него'}
    if suf not in DOCS:
        return {**info, 'note': f'формат {suf or "без расширения"} не читаем — сохраните в DOCX или PDF'}
    try:
        kind, kind_note = _kind(p, suf)
    except Unreadable:
        return {**info, 'note': 'пустой файл'}
    lie = f'; расширение {suf}, а внутри {_KIND_RU[kind]}' if kind_note else ''
    if kind == '.docx':
        out = _docx_state(p, info)
    elif kind == '.pdf':
        out = _pdf_state(p, info)
    elif kind == '.doc' and _OLE_ENCRYPTED in p.read_bytes():
        return {**info, 'note': 'файл защищён паролем — нужен файл без пароля'}
    elif kind in ('.rtf', '.odt') and not have_converter():
        return {**info, 'note': f'{_KIND_RU[kind]} без LibreOffice (или MS Word) на сервере не прочитать — сохраните в DOCX'}
    else:
        out = {**info, 'readable': 'convert', 'note': 'старый формат — переведём в DOCX'}
    return {**out, 'note': out['note'] + lie} if out['readable'] != 'unsupported' else out


def _archive_error(exc: Exception) -> str:
    msg = str(exc).lower()
    if isinstance(exc, zipfile.BadZipFile):
        return 'архив повреждён'
    if 'encrypt' in msg or 'password' in msg:
        return 'архив защищён паролем — нужен архив без пароля'
    if isinstance(exc, NotImplementedError):
        return 'архив сжат неизвестным методом — пересохраните в ZIP'
    if isinstance(exc, RuntimeError) and '7-zip' in msg:
        return 'на сервере нет 7-Zip / unrar — распакуйте архив и загрузите файлы'
    if isinstance(exc, (subprocess.CalledProcessError, subprocess.TimeoutExpired)):
        return 'архив повреждён или защищён паролем'
    return f'архив не распаковать ({type(exc).__name__})'


class _Collector:
    """Обход загрузки: архивы распаковываются во временную папку внутри work_dir, лимиты считаются по ходу."""

    def __init__(self, work_dir: Path):
        self.staging = Path(tempfile.mkdtemp(prefix='.unpack-', dir=work_dir))
        self.unpacked = 0
        self.found: list[tuple[Path, dict]] = []   # (откуда взять файл, что про него ответить)

    def take(self, src: Path, name: str, depth: int = 0, where: str = '') -> None:
        size = src.stat().st_size
        if size > MAX_FILE:
            raise UploadLimitError(f'Файл «{name}»{where} — {_mb(size)} МБ, можно не больше {MAX_FILE // 2**20} МБ')
        if Path(name).suffix.lower() in ARCHIVES and size:
            self.archive(src, name, depth)
        else:
            self.found.append((src, classify(src, name)))

    def archive(self, src: Path, name: str, depth: int) -> None:
        if depth >= MAX_DEPTH:
            self.found.append((src, _item(name, src.stat().st_size, 'unsupported',
                                          f'архив вложен глубже {MAX_DEPTH} уровней — распакуйте его сами')))
            return
        dest = self.staging / str(len(list(self.staging.iterdir())))
        try:
            inner = unpack(src, dest, max_bytes=MAX_UNZIPPED - self.unpacked)
        except ArchiveTooBig as exc:
            raise UploadLimitError(f'Архив «{name}»: после распаковки больше {MAX_UNZIPPED // 2**20} МБ '
                                   '(вместе с другими архивами загрузки) — разделите пакет') from exc
        except Exception as exc:  # noqa: BLE001 — битый архив не валит загрузку
            self.found.append((src, _item(name, src.stat().st_size, 'unsupported', _archive_error(exc))))
            return
        if len(inner) > MAX_ENTRIES:
            raise UploadLimitError(f'Архив «{name}»: больше {MAX_ENTRIES} файлов — это не пакет документов')
        self.unpacked += sum(p.stat().st_size for p in inner)
        if not inner:
            self.found.append((src, _item(name, src.stat().st_size, 'unsupported', 'в архиве нет файлов')))
        for p in inner:
            self.take(p, safe_name(p.name), depth + 1, where=f' в архиве «{name}»')


def inspect_upload(paths: list[Path], work_dir: Path) -> list[dict]:
    """Разобрать загруженные файлы: архивы распаковать, лимиты проверить, годные положить в work_dir.

    Возвращает по dict на каждый файл (из архива — по файлу содержимого): {name, size, readable, note, path[, pages]};
    path — где файл лежит в work_dir, у unsupported — None (в work_dir не кладётся). Лимиты — UploadLimitError
    (ValueError) с русским текстом, тогда в work_dir ничего не пишется. Файл с тем же именем, что уже был в work_dir,
    заменяется; одинаковые имена внутри одной загрузки получают « (2)».
    """
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    col = _Collector(work_dir)
    try:
        for p in map(Path, paths):
            if p.is_symlink() or not p.is_file():
                col.found.append((p, _item(safe_name(p.name), 0, 'unsupported', 'не файл')))
                continue
            col.take(p, safe_name(p.name))
        kept = [(src, it) for src, it in col.found if it['readable'] != 'unsupported']
        if len(kept) > MAX_FILES:
            raise UploadLimitError(f'В пакете {len(kept)} файлов, можно не больше {MAX_FILES}')
        out, taken = [], set()
        for src, it in col.found:
            if it['readable'] == 'unsupported':
                out.append({**it, 'path': None})
                continue
            name, stem, suf, n = it['name'], Path(it['name']).stem, Path(it['name']).suffix, 1
            while name.lower() in taken:
                n += 1
                name = f'{stem} ({n}){suf}'
            taken.add(name.lower())
            dst = work_dir / name
            if src.is_relative_to(col.staging):
                shutil.move(src, dst)
            elif src.resolve() != dst.resolve():
                shutil.copyfile(src, dst)
            out.append({**it, 'name': name, 'path': dst})
        return out
    finally:
        shutil.rmtree(col.staging, ignore_errors=True)


def save_uploads(uploads: list[tuple[str, bytes]], work_dir: Path) -> list[dict]:
    """То же для загрузки из HTTP: (имя от клиента, байты) → inspect_upload. Имя клиента обезвреживается."""
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    for name, data in uploads:     # до записи на диск: 60 МБ не пишем, чтобы потом отказать
        if len(data) > MAX_FILE:
            raise UploadLimitError(f'Файл «{safe_name(name)}» — {_mb(len(data))} МБ, '
                                   f'можно не больше {MAX_FILE // 2**20} МБ')
    tmp = Path(tempfile.mkdtemp(prefix='.upload-', dir=work_dir))
    try:
        paths = []
        for i, (name, data) in enumerate(uploads):
            p = tmp / str(i) / safe_name(name)
            p.parent.mkdir()
            p.write_bytes(data)
            paths.append(p)
        return inspect_upload(paths, work_dir)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def public(item: dict) -> dict:
    """Для ответа API: без пути на сервере."""
    return {k: v for k, v in item.items() if k != 'path'}
