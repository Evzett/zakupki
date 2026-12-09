"""XML-извещения 44-ФЗ из открытых данных ЕИС: FTP или архивы, скачанные заранее.

Раскладка FTP открытых данных: /fcs_regions/<Регион>/notifications/{currMonth,prevMonth,}/notification_<Регион>_
<ГГГГММДДЧЧ>_<ГГГГММДДЧЧ>_<NNN>.xml.zip, логин/пароль free/free. В архивах — XML извещений с номером закупки,
НМЦК, ОКПД2 и ссылками на вложения (`attachment/url`). Ссылки кладутся в таблицу links, и `download` качает файлы
по ним, без страницы «Документы».

Анонимный ftp.zakupki.gov.ru с 2025 г. закрыт (имя не резолвится); если ЕИС откроет его снова или дадут зеркало —
`--host`. Архивы, полученные другим путём (СОИ ЕИС, коллеги), берутся командой `xml`.
"""
from __future__ import annotations

import ftplib
import re
import time
import zipfile
from pathlib import Path

from .parse import parse_notice_xml
from .store import upsert_notice

HOST = 'ftp.zakupki.gov.ru'
USER = PASSWORD = 'free'
SUBDIRS = ('currMonth', 'prevMonth', '')
_RANGE = re.compile(r'_(\d{8})\d{2}_(\d{8})\d{2}_')


def _ymd(d: str) -> str:
    """ДД.ММ.ГГГГ → ГГГГММДД; пусто → пусто."""
    if not d:
        return ''
    dd, mm, yy = d.split('.')
    return f'{yy}{mm}{dd}'


def in_period(name: str, date_from: str = '', date_to: str = '') -> bool:
    """Архив за период [date_from; date_to] (ДД.ММ.ГГГГ) по датам в имени файла. Без дат в имени — берём."""
    m = _RANGE.search(name)
    if not m:
        return True
    a, b = m.group(1), m.group(2)
    return not ((date_to and a > _ymd(date_to)) or (date_from and b < _ymd(date_from)))


def fetch(region: str, root: Path, date_from: str = '', date_to: str = '', host: str = HOST, delay: float = 1.0,
          retries: int = 4, timeout: float = 30, log=print) -> list[Path]:
    """Скачать архивы извещений региона в <root>/ftp/<регион>/. Уже скачанные (тот же размер) пропускаются."""
    dest = Path(root) / 'ftp' / region
    dest.mkdir(parents=True, exist_ok=True)
    last = [0.0]

    def polite():
        wait = delay - (time.monotonic() - last[0])
        if wait > 0:
            time.sleep(wait)
        last[0] = time.monotonic()

    def connect() -> ftplib.FTP:
        polite()
        ftp = ftplib.FTP(host, timeout=timeout)
        ftp.login(USER, PASSWORD)
        return ftp

    ftp = connect()
    names: list[str] = []
    for sub in SUBDIRS:
        path = f'/fcs_regions/{region}/notifications/{sub}'.rstrip('/')
        polite()
        try:
            listing = ftp.nlst(path)
        except ftplib.error_perm:
            continue
        for p in listing:
            n = p.rsplit('/', 1)[-1]
            if n.endswith('.zip') and in_period(n, date_from, date_to):
                names.append(p if '/' in p else f'{path}/{p}')
    log(f'  {region}: архивов за период {len(names)}')
    out = []
    for i, remote in enumerate(names, 1):
        local = dest / remote.rsplit('/', 1)[-1]
        for attempt in range(retries):
            try:
                polite()
                size = ftp.size(remote)
                if local.exists() and size is not None and local.stat().st_size == size:
                    break
                part = local.with_name(local.name + '.part')
                polite()
                with open(part, 'wb') as f:
                    ftp.retrbinary(f'RETR {remote}', f.write)
                part.replace(local)
                break
            except (ftplib.Error, OSError, EOFError) as e:
                log(f'  повтор {attempt + 1}/{retries}: {remote}: {e}')
                if attempt + 1 == retries:
                    local = None
                    break
                time.sleep(min(2 * 2 ** attempt, 120))
                try:
                    ftp.close()
                finally:
                    ftp = connect()
        if local is not None:
            out.append(local)
        if i % 20 == 0 or i == len(names):
            log(f'  {i}/{len(names)} архивов')
    try:
        ftp.quit()
    except (ftplib.Error, OSError, EOFError):
        pass
    return out


def import_xml(db, paths, min_price: float | None = None, okpd: tuple[str, ...] = (), query: str = 'xml',
               log=print) -> dict:
    """Извещения из XML/ZIP → каталог (notices) и ссылки на документы (links). Фильтры: НМЦК и префиксы ОКПД2."""
    st = {'xml': 0, 'notices': 0, 'new': 0, 'links': 0, 'filtered': 0, 'bad': 0}

    def handle(data: bytes) -> None:
        st['xml'] += 1
        n, files = parse_notice_xml(data)
        if n is None:
            st['bad'] += 1
            return
        if min_price is not None and (n.price or 0) < min_price:
            st['filtered'] += 1
            return
        codes = [c.strip() for c in n.extra.get('ОКПД2', '').split(',') if c.strip()]
        if okpd and not any(c.startswith(p) for c in codes for p in okpd):
            st['filtered'] += 1
            return
        st['notices'] += 1
        st['new'] += upsert_notice(db, n, query)
        for f in files:
            db.execute('insert or replace into links(reg_number, uid, name, url) values(?,?,?,?)',
                       (n.reg_number, f['uid'], f['name'], f['url']))
            st['links'] += 1

    for p in map(Path, paths):
        files = sorted(p.rglob('*')) if p.is_dir() else [p]
        for f in files:
            name = f.name.lower()
            try:
                if name.endswith('.zip'):
                    with zipfile.ZipFile(f) as z:
                        for info in z.infolist():
                            if info.filename.lower().endswith('.xml'):
                                handle(z.read(info))
                elif name.endswith('.xml'):
                    handle(f.read_bytes())
            except (zipfile.BadZipFile, OSError) as e:
                st['bad'] += 1
                log(f'  не прочитан {f}: {e}')
            db.commit()
    log(f'  XML: {st}')
    return st
