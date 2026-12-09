"""Скачивание файлов извещений, распаковка архивов, отбор файлов для проверки, дедупликация по SHA-256."""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

from .client import EisClient, filename_from
from .parse import documents_url, parse_documents, parse_search, total_pages
from .store import ROOT, upsert_notice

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


def unpack(archive: Path, dest: Path) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffix.lower() == '.zip':
        out = []
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                raw = info.filename
                if not info.flag_bits & 0x800:  # имена без UTF-8 флага — обычно cp866 из Windows-архиватора
                    try:
                        raw = raw.encode('cp437').decode('cp866')
                    except (UnicodeEncodeError, UnicodeDecodeError):
                        pass
                target = dest / _safe(Path(raw).name)
                with z.open(info) as src, open(target, 'wb') as dst:
                    shutil.copyfileobj(src, dst)
                out.append(target)
        return out
    exe = shutil.which('7z') or shutil.which('7za')
    if not exe:
        raise RuntimeError('для .rar и .7z нужен 7-Zip в PATH')
    before = set(dest.rglob('*'))
    subprocess.run([exe, 'e', '-y', f'-o{dest}', str(archive)], check=True, capture_output=True, timeout=300)
    return [p for p in dest.rglob('*') if p.is_file() and p not in before]


def register_file(db, reg: str, uid: str, path: Path, url: str = '', from_archive: str | None = None) -> str:
    """Записать файл в каталог. Повтор по хэшу внутри закупки помечается duplicate и в проверку не идёт."""
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    dup = db.execute('select 1 from files where reg_number=? and sha256=? and status="ok"', (reg, sha)).fetchone()
    ext = path.suffix.lower()
    status = 'duplicate' if dup else ('ok' if ext in CHECK_EXT or ext in ARCHIVES else 'skipped')
    db.execute('insert or replace into files(reg_number,uid,name,url,path,sha256,size,ext,is_tz,from_archive,status) '
               'values(?,?,?,?,?,?,?,?,?,?,?)',
               (reg, uid, path.name, url, str(path), sha, len(data), ext, int(status == 'ok' and is_tz(path.name)),
                from_archive, status))
    return status


def _add_with_archives(db, reg: str, uid: str, path: Path, url: str = '') -> None:
    if register_file(db, reg, uid, path, url) == 'ok' and path.suffix.lower() in ARCHIVES:
        try:
            for x in unpack(path, path.parent / (path.stem + '_files')):
                register_file(db, reg, f'{uid}/{x.name}', x, from_archive=path.name)
        except Exception as e:  # noqa: BLE001
            db.execute('update files set status="failed", error=? where reg_number=? and uid=?', (str(e)[:300], reg, uid))


def download_notice(cli: EisClient, db, reg: str, url: str, root: Path = ROOT) -> int:
    links = parse_documents(cli.get(documents_url(url)).text)
    folder = root / 'packages' / reg
    folder.mkdir(parents=True, exist_ok=True)
    n = 0
    for f in links:
        if db.execute('select 1 from files where reg_number=? and uid=? and status in ("ok","duplicate")', (reg, f['uid'])).fetchone():
            continue
        try:
            r = cli.get(f['url'])
            name = _safe(filename_from(r, f['name'] or f['uid']))
            path = folder / name
            if path.exists():
                path = folder / f'{path.stem}_{f["uid"][:6]}{path.suffix}'
            path.write_bytes(r.content)
            _add_with_archives(db, reg, f['uid'], path, f['url'])
            n += 1
        except Exception as e:  # noqa: BLE001
            db.execute('insert or replace into files(reg_number,uid,name,url,status,error) values(?,?,?,?,"failed",?)',
                       (reg, f['uid'], f['name'], f['url'], str(e)[:300]))
    status = 'downloaded' if n or links else 'no_files'
    db.execute('update notices set status=?, error=null where reg_number=?', (status, reg))
    db.commit()
    return n


def download_all(cli: EisClient, db, limit: int | None = None, root: Path = ROOT, log=print) -> dict:
    rows = db.execute("select reg_number, url from notices where status in ('found','download_failed') "
                      "order by published desc" + (f' limit {int(limit)}' if limit else '')).fetchall()
    done = failed = files = 0
    for i, r in enumerate(rows, 1):
        try:
            files += download_notice(cli, db, r['reg_number'], r['url'], root)
            done += 1
        except Exception as e:  # noqa: BLE001
            failed += 1
            db.execute("update notices set status='download_failed', error=? where reg_number=?", (str(e)[:300], r['reg_number']))
            db.commit()
        if i % 10 == 0 or i == len(rows):
            log(f'  {i}/{len(rows)}: скачано закупок {done}, ошибок {failed}, файлов {files}')
    return {'notices': done, 'failed': failed, 'files': files}


def import_dir(db, src: Path, root: Path = ROOT, log=print) -> int:
    """Пакеты, скачанные вручную: каждая подпапка — одна закупка. Имя папки, в котором есть номер из 19 цифр, станет номером."""
    n = 0
    for d in sorted(p for p in Path(src).iterdir() if p.is_dir()):
        m = re.search(r'\d{19}', d.name)
        reg = m.group(0) if m else 'local-' + hashlib.sha1(d.name.encode()).hexdigest()[:10]
        folder = root / 'packages' / reg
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
