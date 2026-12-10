"""Скачивание файлов извещений, распаковка архивов, отбор файлов для проверки, дедупликация по SHA-256."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

from .client import EisClient, TooLarge
from .parse import documents_url, parse_documents, parse_search, total_pages
from .store import PACKAGES, ROOT, upsert_notice

CHECK_EXT = {'.docx', '.doc', '.pdf', '.rtf'}
ARCHIVES = {'.zip', '.rar', '.7z'}
# файлы, которые к ТЗ не относятся: смета-расчёт цены, требования к заявке, проект контракта отдельно не берём
NOT_TZ = re.compile(r'нмцк|обосновани\w* (начальн|цен)|расч[её]т\w* (нмц|цен)|требовани\w* к (содержани|составу) заявк|'
                    r'инструкци\w* по заполнени|проект\w* контракт|протокол|разъяснени', re.I)
SEARCH = '/epz/order/extendedsearch/results.html'


def search(cli: EisClient, db, query: str = '', date_from: str = '', date_to: str = '', pages: int = 10,
           per_page: int = 50, extra: dict | None = None, log=print) -> int:
    """Расширенный поиск ЕИС по 44-ФЗ → закупки в каталог. Возвращает число новых."""
    params = {'searchString': query, 'morphology': 'on', 'fz44': 'on', 'af': 'on', 'ca': 'on', 'pc': 'on',
              'sortBy': 'PUBLISH_DATE', 'sortDirection': 'false', 'recordsPerPage': f'_{per_page}',
              'showLotsInfoHidden': 'false', 'currencyIdGeneral': '-1',
              'publishDateFrom': date_from, 'publishDateTo': date_to, **(extra or {})}
    new = 0
    for p in range(1, pages + 1):
        page = cli.get(SEARCH, **{**params, 'pageNumber': str(p)}).text
        found = parse_search(page)
        new += sum(upsert_notice(db, n, query) for n in found)
        db.commit()
        last = total_pages(page)
        log(f'  страница {p}/{last or "?"}: {len(found)} закупок, новых всего {new}')
        if not found or (last and p >= last):
            break
    return new


def is_tz(name: str) -> bool:
    return Path(name).suffix.lower() in CHECK_EXT and not NOT_TZ.search(name)


def _safe(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .')[:150] or 'file'


# служебные файлы архиваторов и ОС: в пакет не берём
SERVICE = re.compile(r'(^|/)(__MACOSX|\.DS_Store|Thumbs\.db|desktop\.ini|\._[^/]*)(/|$)', re.I)
_CHUNK = 1 << 20


class ArchiveTooBig(ValueError):
    """Содержимое архива больше разрешённого (защита от zip-бомбы); сколько байт уже распаковано — в .unpacked."""

    def __init__(self, msg: str, unpacked: int = 0):
        super().__init__(msg)
        self.unpacked = unpacked


def _zip_name(info: zipfile.ZipInfo) -> str:
    raw = info.filename
    if not info.flag_bits & 0x800:  # имена без UTF-8 флага — обычно cp866 из Windows-архиватора
        try:
            raw = raw.encode('cp437').decode('cp866')
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return raw.replace('\\', '/')


def _unique(dest: Path, name: str, taken: set[str]) -> Path:
    """Одинаковые имена из разных папок архива не затирают друг друга: «имя (2).docx»."""
    stem, suf, n = Path(name).stem, Path(name).suffix, 1
    while name.lower() in taken:
        n += 1
        name = f'{stem} ({n}){suf}'
    taken.add(name.lower())
    return dest / name


def unpack(archive: Path, dest: Path, max_bytes: int | None = None) -> list[Path]:
    """Распаковать архив в dest «плоско» (без папок), имена обезврежены; служебные файлы и симлинки пропускаются.

    max_bytes — сколько можно распаковать: проверяется заявленный размер до распаковки и фактический по ходу
    (zip-бомба), иначе ArchiveTooBig.
    """
    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffix.lower() == '.zip':
        out, taken, total = [], set(), 0
        with zipfile.ZipFile(archive) as z:
            infos = [i for i in z.infolist() if not i.is_dir() and not SERVICE.search(_zip_name(i))
                     and (i.external_attr >> 16) & 0o170000 != 0o120000]          # симлинк в архиве — не файл
            if max_bytes is not None and sum(i.file_size for i in infos) > max_bytes:
                raise ArchiveTooBig(f'заявленный размер содержимого больше {max_bytes // 2**20} МБ')
            for info in infos:
                target = _unique(dest, _safe(Path(_zip_name(info)).name), taken)
                with z.open(info) as src, open(target, 'wb') as dst:
                    while chunk := src.read(_CHUNK):
                        total += len(chunk)
                        if max_bytes is not None and total > max_bytes:   # заявленный размер соврал
                            dst.close()
                            target.unlink(missing_ok=True)
                            raise ArchiveTooBig(f'после распаковки больше {max_bytes // 2**20} МБ', total)
                        dst.write(chunk)
                out.append(target)
        return out
    before = set(dest.rglob('*'))
    _unpack_external(archive, dest, max_bytes)
    out = []
    for p in sorted(dest.rglob('*')):
        if p in before:
            continue
        if p.is_symlink():                                   # симлинк из архива может смотреть за пределы dest
            p.unlink()
        elif p.is_file() and SERVICE.search(p.relative_to(dest).as_posix()):
            p.unlink()
        elif p.is_file():
            out.append(p)
    return out


def _du(d: Path) -> int:
    return sum(p.lstat().st_size for p in d.rglob('*') if not p.is_dir() or p.is_symlink())


def _run_unpacker(cmd: list[str], dest: Path, max_bytes: int | None, timeout: float = 300) -> None:
    """Внешний распаковщик; с max_bytes — следим за размером папки по ходу и останавливаем, если перерос."""
    if max_bytes is None:
        subprocess.run(cmd, check=True, capture_output=True, timeout=timeout)
        return
    import time
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.monotonic()
    try:
        while proc.poll() is None:
            if (size := _du(dest)) > max_bytes:
                raise ArchiveTooBig(f'после распаковки больше {max_bytes // 2**20} МБ', size)
            if time.monotonic() - t0 > timeout:
                raise subprocess.TimeoutExpired(cmd, timeout)
            time.sleep(0.05)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    if (size := _du(dest)) > max_bytes:
        raise ArchiveTooBig(f'после распаковки больше {max_bytes // 2**20} МБ', size)
    if proc.returncode:
        raise subprocess.CalledProcessError(proc.returncode, cmd)


_7Z_FORMATS: dict[str, frozenset[str]] = {}


def _7z_formats(exe: str) -> frozenset[str]:
    """Какие форматы умеет этот 7z (`7z i`). p7zip в Fedora/RHEL собран без кодека RAR."""
    if exe not in _7Z_FORMATS:
        try:
            out = subprocess.run([exe, 'i'], capture_output=True, text=True, timeout=30).stdout
        except (OSError, subprocess.SubprocessError):
            out = ''
        # раздел Formats: строки « 0 CK  Rar  rar r00  52 61 72 21…» — имя формата и расширения; берём все слова
        section = out.split('Formats:', 1)[-1].split('Codecs:', 1)[0] if 'Formats:' in out else ''
        _7Z_FORMATS[exe] = frozenset(t.lower() for t in section.split())
    return _7Z_FORMATS[exe]


_7Z_WINDOWS = (r'C:\Program Files\7-Zip\7z.exe', r'C:\Program Files (x86)\7-Zip\7z.exe')


def find_7z() -> str | None:
    """7-Zip: 7z / 7za в PATH, 7zz (пакет 7zip в Debian bookworm), на Windows — папка установки 7-Zip:
    установщик 7-Zip не добавляет себя в PATH (ZAKUP-120, ноутбук защиты)."""
    for name in ('7z', '7za', '7zz'):
        if exe := shutil.which(name):
            return exe
    if os.name == 'nt':
        return next((c for c in _7Z_WINDOWS if os.path.isfile(c)), None)
    return None


def _unpack_cmds(archive: Path, dest: Path) -> list[list[str]]:
    """Распаковщики, которые могут открыть этот архив, по порядку: 7-Zip, unrar (для .rar), bsdtar (.rar и .7z).

    7z получает тип явно (-trar, затем -trar5 / -t7z): без кодека RAR он иначе ищет внутри файла знакомую сигнатуру и
    «распаковывает» вложенный .docx на _rels/.rels, word/document.xml… вместо самого .docx.
    """
    kind = archive.suffix.lower().lstrip('.')
    cmds = []
    if (exe := find_7z()) and kind in _7z_formats(exe):
        cmds.append([exe, 'e', '-y', f'-t{kind}', f'-o{dest}', str(archive)])
        # -trar в 7-Zip — только RAR4; RAR5 (сигнатура Rar!\x1a\x07\x01\x00) отдельный тип: «Is not archive».
        # В выгрузке ЕИС 11.12 так не открывались 104 архива из 75 закупок
        if kind == 'rar' and 'rar5' in _7z_formats(exe):
            cmds.append([exe, 'e', '-y', '-trar5', f'-o{dest}', str(archive)])
    if kind == 'rar' and (exe := shutil.which('unrar')):
        cmds.append([exe, 'e', '-o+', '-y', str(archive), f'{dest}{os.sep}'])
    if exe := shutil.which('bsdtar'):
        cmds.append([exe, '-x', '-f', str(archive), '-C', str(dest)])
    if not cmds:
        raise RuntimeError(f'для .{kind} нужен 7-Zip с поддержкой {kind.upper()} (или unrar / bsdtar) в PATH')
    return cmds


def can_unpack(suffix: str) -> bool:
    """Есть ли на машине распаковщик для .rar / .7z (тесты пропускают RAR-случаи, если нет)."""
    try:
        return bool(_unpack_cmds(Path('x' + suffix), Path('.')))
    except RuntimeError:
        return False


def _unpack_external(archive: Path, dest: Path, max_bytes: int | None) -> None:
    """Пробуем распаковщики по очереди; отказ одного (нет кодека, неизвестный вариант формата) — следующий."""
    before = set(dest.rglob('*'))
    err: Exception | None = None
    for cmd in _unpack_cmds(archive, dest):
        try:
            _run_unpacker(cmd, dest, max_bytes)
            return
        except subprocess.CalledProcessError as e:
            err = e
            for p in sorted(set(dest.rglob('*')) - before, reverse=True):   # недораспакованное — убрать
                p.rmdir() if p.is_dir() and not p.is_symlink() else p.unlink()
    raise err


def _sha256(path: Path) -> str:
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _hardlink_same(db, sha: str, path: Path) -> int:
    """Такой же файл (по SHA-256) уже лежит на диске в другой закупке или папке → заменить копию жёсткой ссылкой.

    Раскладка <номер>/<файлы> сохраняется, а место занимает один экземпляр. Возвращает сэкономленные байты.
    """
    for (other,) in db.execute('select path from files where sha256=? and path is not null and path<>? '
                               'and status in ("ok","duplicate","skipped")', (sha, str(path))):
        src = Path(other)
        try:
            if not src.is_file() or src.samefile(path):
                continue
            tmp = path.with_name(path.name + '.lnk')
            os.link(src, tmp)
            os.replace(tmp, path)
            return src.stat().st_size
        except OSError:  # другая файловая система, нет прав — оставляем копию
            return 0
    return 0


def register_file(db, reg: str, uid: str, path: Path, url: str = '', from_archive: str | None = None,
                  stats: dict | None = None) -> str:
    """Записать файл в каталог. Повтор по хэшу внутри закупки помечается duplicate и в проверку не идёт;
    одинаковые файлы на диске (в т. ч. в разных закупках) заменяются жёсткими ссылками."""
    sha = _sha256(path)
    size = path.stat().st_size
    dup = db.execute('select 1 from files where reg_number=? and sha256=? and status="ok" and uid<>?',
                     (reg, sha, uid)).fetchone()
    saved = _hardlink_same(db, sha, path)
    if stats is not None:
        stats['bytes_saved'] = stats.get('bytes_saved', 0) + saved
    ext = path.suffix.lower()
    status = 'duplicate' if dup else ('ok' if ext in CHECK_EXT or ext in ARCHIVES else 'skipped')
    db.execute('insert or replace into files(reg_number,uid,name,url,path,sha256,size,ext,is_tz,from_archive,status) '
               'values(?,?,?,?,?,?,?,?,?,?,?)',
               (reg, uid, path.name, url, str(path), sha, size, ext, int(status == 'ok' and is_tz(path.name)),
                from_archive, status))
    return status


def _add_with_archives(db, reg: str, uid: str, path: Path, url: str = '', stats: dict | None = None,
                       from_archive: str | None = None, depth: int = 0) -> str:
    """Файл в каталог; архив — распаковать рядом (<имя>_files) и разобрать содержимое, архив в архиве — тоже (до 3 уровней)."""
    status = register_file(db, reg, uid, path, url, from_archive=from_archive, stats=stats)
    if status == 'ok' and path.suffix.lower() in ARCHIVES and depth < 3:
        try:
            for x in unpack(path, path.parent / (path.stem + '_files')):
                _add_with_archives(db, reg, f'{uid}/{x.name}', x, from_archive=path.name, stats=stats, depth=depth + 1)
        except Exception as e:  # noqa: BLE001
            db.execute('update files set status="failed", error=? where reg_number=? and uid=?', (str(e)[:300], reg, uid))
    return status


class RunLog:
    """Журнал выгрузки: события в logs/download-<время>.log, итог «скачано / ошибки / пропущено» в конце
    и в logs/last_download.json."""

    KEYS = ('notices_done', 'notices_partial', 'notices_failed', 'files_downloaded', 'files_failed',
            'skipped_existing', 'skipped_too_large', 'duplicates', 'bytes', 'bytes_saved')

    def __init__(self, root: Path, echo=print):
        self.dir = Path(root) / 'logs'
        self.dir.mkdir(parents=True, exist_ok=True)
        self.started = datetime.now()
        self.path = self.dir / f'download-{self.started:%Y%m%d-%H%M%S}.log'
        self.f = open(self.path, 'a', encoding='utf-8')
        self.echo = echo
        self.c = dict.fromkeys(self.KEYS, 0)
        self.stopped = ''

    def write(self, msg: str, echo: bool = False) -> None:
        self.f.write(f'{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n')
        self.f.flush()
        if echo:
            self.echo(msg)

    def summary(self) -> dict:
        c = self.c
        skipped = c['skipped_existing'] + c['skipped_too_large'] + c['duplicates']
        return {**c, 'downloaded': c['files_downloaded'], 'errors': c['files_failed'] + c['notices_failed'],
                'skipped': skipped, 'gb': round(c['bytes'] / 2**30, 2), 'saved_gb': round(c['bytes_saved'] / 2**30, 2),
                'started': self.started.isoformat(timespec='seconds'), 'finished': datetime.now().isoformat(timespec='seconds'),
                'stopped': self.stopped, 'log': str(self.path)}

    def line(self) -> str:
        s = self.summary()
        return (f"скачано {s['downloaded']} файлов ({s['gb']} ГБ), ошибки {s['errors']} "
                f"(закупок {s['notices_failed']}, файлов {s['files_failed']}), пропущено {s['skipped']} "
                f"(уже были {s['skipped_existing']}, больше лимита {s['skipped_too_large']}, дубли {s['duplicates']}); "
                f"закупок готово {s['notices_done']}, частично {s['notices_partial']}; "
                f"жёсткие ссылки сэкономили {s['saved_gb']} ГБ")

    def close(self) -> dict:
        s = self.summary()
        self.write('ИТОГ: ' + self.line() + (f' — остановлено: {self.stopped}' if self.stopped else ''), echo=True)
        (self.dir / 'last_download.json').write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding='utf-8')
        self.f.close()
        return s


def _target_picker(db, folder: Path, uid: str):
    """Путь для файла: имя из ЕИС; если такое имя уже занято другим файлом каталога — с хвостом из uid.
    Файл, оставшийся от оборванного запуска (на диске, но не в каталоге), перезаписывается."""
    def pick(name: str) -> Path:
        path = folder / _safe(name)
        taken = db.execute('select 1 from files where path=? and uid<>?', (str(path), uid)).fetchone()
        return path.with_name(f'{path.stem}_{uid[:8]}{path.suffix}') if taken else path
    return pick


def notice_links(cli: EisClient | None, db, reg: str, url: str) -> list[dict]:
    """Ссылки на документы: из XML-извещения (таблица links), иначе со страницы «Документы»."""
    rows = db.execute('select uid, name, url from links where reg_number=?', (reg,)).fetchall()
    if rows:
        return [dict(r) for r in rows]
    return parse_documents(cli.get(documents_url(url)).text)


def download_notice(cli: EisClient, db, reg: str, url: str, root: Path = ROOT, max_bytes: int | None = None,
                    run: RunLog | None = None) -> int:
    links = notice_links(cli, db, reg, url)
    folder = root / PACKAGES / reg
    folder.mkdir(parents=True, exist_ok=True)
    c = run.c if run else {}
    n = failed = 0
    for f in links:
        if db.execute('select 1 from files where reg_number=? and uid=? and status in ("ok","duplicate","skipped","skipped_too_large")',
                      (reg, f['uid'])).fetchone():
            c['skipped_existing'] = c.get('skipped_existing', 0) + 1
            continue
        try:
            path, size = cli.download(f['url'], folder, f['name'] or f['uid'], max_bytes, _target_picker(db, folder, f['uid']))
            status = _add_with_archives(db, reg, f['uid'], path, f['url'], stats=c)
            n += 1
            c['files_downloaded'] = c.get('files_downloaded', 0) + 1
            c['bytes'] = c.get('bytes', 0) + size
            if status == 'duplicate':
                c['duplicates'] = c.get('duplicates', 0) + 1
            if run:
                run.write(f'ok {reg} {path.name} {size} {status}')
        except TooLarge as e:
            db.execute('insert or replace into files(reg_number,uid,name,url,status,error) values(?,?,?,?,"skipped_too_large",?)',
                       (reg, f['uid'], f['name'], f['url'], str(e)[:300]))
            c['skipped_too_large'] = c.get('skipped_too_large', 0) + 1
            if run:
                run.write(f'too_large {reg} {f["name"]} {e}')
        except Exception as e:  # noqa: BLE001
            failed += 1
            db.execute('insert or replace into files(reg_number,uid,name,url,status,error) values(?,?,?,?,"failed",?)',
                       (reg, f['uid'], f['name'], f['url'], str(e)[:300]))
            c['files_failed'] = c.get('files_failed', 0) + 1
            if run:
                run.write(f'error {reg} {f["name"]} {f["url"]} {e}')
        db.commit()  # после каждого файла: обрыв не теряет уже скачанное
    # partial — часть файлов не скачалась: при следующем запуске закупка возьмётся снова, готовые файлы пропустятся
    status = 'partial' if failed else ('downloaded' if links else 'no_files')
    db.execute('update notices set status=?, error=? where reg_number=?',
               (status, f'не скачано файлов: {failed}' if failed else None, reg))
    db.commit()
    return n


PENDING = ('found', 'download_failed', 'partial')


def download_all(cli: EisClient, db, limit: int | None = None, root: Path = ROOT, log=print,
                 max_mb: float | None = 50, min_free_gb: float = 5, force: bool = False) -> dict:
    """Скачать файлы всех закупок, которые ещё не скачаны (или скачаны не целиком). Повторный запуск продолжает
    с места обрыва. Перед стартом — оценка места, во время работы — остановка, если свободно меньше min_free_gb."""
    from .disk import estimate, free_bytes
    q = ','.join('?' * len(PENDING))
    rows = db.execute(f'select reg_number, url from notices where status in ({q}) order by published desc'
                      + (f' limit {int(limit)}' if limit else ''), PENDING).fetchall()
    est = estimate(db, root, pending=len(rows))
    log(est['text'])
    if not est['fits'] and not force:
        raise SystemExit('Мало места на диске для выгрузки (см. оценку выше). Освободите место, уменьшите --limit '
                         'или запустите с --force.')
    run = RunLog(root, echo=log)
    run.write(f'старт: закупок в очереди {len(rows)}; {est["text"]}', echo=False)
    max_bytes = int(max_mb * 2**20) if max_mb else None
    try:
        for i, r in enumerate(rows, 1):
            if free_bytes(root) < min_free_gb * 2**30:
                run.stopped = f'на диске осталось меньше {min_free_gb} ГБ'
                break
            try:
                download_notice(cli, db, r['reg_number'], r['url'], root, max_bytes, run)
                st = db.execute('select status from notices where reg_number=?', (r['reg_number'],)).fetchone()[0]
                run.c['notices_partial' if st == 'partial' else 'notices_done'] += 1
            except Exception as e:  # noqa: BLE001
                run.c['notices_failed'] += 1
                db.execute("update notices set status='download_failed', error=? where reg_number=?", (str(e)[:300], r['reg_number']))
                db.commit()
                run.write(f'notice_error {r["reg_number"]} {e}')
            if i % 10 == 0 or i == len(rows):
                run.write(f'{i}/{len(rows)}: ' + run.line(), echo=True)
    except KeyboardInterrupt:
        run.stopped = 'прервано (Ctrl+C / SIGINT); повторный запуск продолжит'
    return run.close()


def import_dir(db, src: Path, root: Path = ROOT, log=print) -> int:
    """Пакеты, скачанные вручную: каждая подпапка — одна закупка. Имя папки, в котором есть номер из 19 цифр, станет номером."""
    n = 0
    for d in sorted(p for p in Path(src).iterdir() if p.is_dir()):
        m = re.search(r'\d{19}', d.name)
        reg = m.group(0) if m else 'local-' + hashlib.sha1(d.name.encode()).hexdigest()[:10]
        folder = root / PACKAGES / reg
        folder.mkdir(parents=True, exist_ok=True)
        db.execute("insert or ignore into notices(reg_number, object, status, query) values(?,?,'imported','import')",
                   (reg, d.name))
        for f in sorted(p for p in d.rglob('*') if p.is_file()):
            target = folder / _safe(f.name)
            shutil.copy2(f, target)
            _add_with_archives(db, reg, 'local/' + f.relative_to(d).as_posix(), target)
        db.commit()
        n += 1
        log(f'  {reg}: {d.name}')
    return n
