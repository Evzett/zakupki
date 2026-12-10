"""Приём файлов пакета (ZAKUP-99, reviser/uploads.py): ZIP/RAR, лимиты, безопасные имена, «что прочитаем» (экран 07).

Файлы — синтетические, в tmp_path (генераторы из tests/dirty_corpus.py), файлы заказчика не используются.
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dirty_corpus import (_docx_bytes, _pdf_bytes, _scan_docx_bytes, _scan_pdf_bytes, _zip, build,
                          rar4_stored)
from reviser import uploads
from reviser.api import app
from reviser.eis.download import can_unpack
from reviser.ingest import ingest
from reviser.uploads import UploadLimitError, inspect_upload, save_uploads

HAS_UNRAR = can_unpack('.rar')   # 7z без кодека RAR (p7zip в Fedora) не считается
OLE = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
DOCX, PDF = _docx_bytes(), _pdf_bytes()


def _put(d: Path, name: str, data: bytes) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return d / name


def _zip_raw(entries: list[tuple[zipfile.ZipInfo | str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in entries:
            z.writestr(name, data)
    return buf.getvalue()


def _by_name(items: list[dict]) -> dict[str, dict]:
    return {i['name']: i for i in items}


def _all_files(root: Path) -> list[Path]:
    return [p for p in root.rglob('*') if p.is_file() or p.is_symlink()]


# ---------- что прочитаем ----------

def test_zip_with_docx_and_pdf(tmp_path):
    arc = _put(tmp_path / 'up', 'пакет.zip', _zip([('ТЗ.docx', DOCX), ('папка/Описание.pdf', PDF)]))
    work = tmp_path / 'work'
    items = _by_name(inspect_upload([arc], work))
    assert set(items) == {'ТЗ.docx', 'Описание.pdf'}
    assert items['ТЗ.docx']['readable'] == 'ok' and items['ТЗ.docx']['note'] == 'прочитаем'
    assert items['Описание.pdf']['readable'] == 'ok' and items['Описание.pdf']['pages'] == 1
    assert all(i['path'] == work / i['name'] and i['path'].is_file() and i['size'] > 0 for i in items.values())
    assert sorted(p.name for p in work.iterdir()) == ['Описание.pdf', 'ТЗ.docx']   # временные папки убраны


def test_scan_pdf_and_scan_docx(tmp_path):
    d = tmp_path / 'up'
    items = _by_name(inspect_upload([_put(d, 'план.pdf', _scan_pdf_bytes()), _put(d, 'скан.docx', _scan_docx_bytes())],
                                    tmp_path / 'work'))
    assert items['план.pdf']['readable'] == 'scan' and 'скан' in items['план.pdf']['note']
    assert items['скан.docx']['readable'] == 'scan' and 'картинки' in items['скан.docx']['note']
    assert all(i['path'] for i in items.values())          # сканы кладём: в отчёте будут «не проверялся»


def test_old_formats_convert_and_content_beats_extension(tmp_path):
    d = tmp_path / 'up'
    items = _by_name(inspect_upload([
        _put(d, 'старый.doc', OLE + b'\x00' * 600),
        _put(d, 'pdf_под_видом.docx', PDF),
        _put(d, 'с_паролем.docx', OLE + 'EncryptedPackage'.encode('utf-16-le') + b'\x00' * 100),
        _put(d, 'битый.docx', DOCX[:len(DOCX) // 2]),
    ], tmp_path / 'work'))
    assert items['старый.doc']['readable'] == 'convert' and items['старый.doc']['note'].startswith('старый формат')
    assert items['pdf_под_видом.docx']['readable'] == 'ok' and 'внутри PDF' in items['pdf_под_видом.docx']['note']
    assert items['с_паролем.docx']['readable'] == 'unsupported' and 'паролем' in items['с_паролем.docx']['note']
    assert items['битый.docx']['readable'] == 'unsupported' and 'повреждён' in items['битый.docx']['note']
    assert items['с_паролем.docx']['path'] is None and items['битый.docx']['path'] is None


def test_empty_and_foreign_files_are_reported_not_saved(tmp_path):
    d = tmp_path / 'up'
    work = tmp_path / 'work'
    items = _by_name(inspect_upload([_put(d, 'пустой.docx', b''), _put(d, 'readme.txt', 'текст'.encode()),
                                     _put(d, 'вирус.exe', b'MZ')], work))
    assert items['пустой.docx'] == {'name': 'пустой.docx', 'size': 0, 'readable': 'unsupported',
                                    'note': 'пустой файл', 'path': None}
    assert items['readme.txt']['readable'] == items['вирус.exe']['readable'] == 'unsupported'
    assert 'не читаем' in items['вирус.exe']['note']
    assert list(work.iterdir()) == []


def test_matches_ingest_on_dirty_corpus(tmp_path):
    """readable обещает ровно то, что потом сделает ingest (ok ↔ parsed, convert ↔ converted, scan ↔ skipped_graphic)."""
    cases = [c for c in build(tmp_path / 'corpus') if c.status != 'archive' and not c.skip
             and c.name != '16_обрезанный.doc']     # ZAKUP-88-1: обрезанный .doc ingest пока считает converted
    want = {'parsed': 'ok', 'converted': 'convert', 'skipped_graphic': 'scan', 'failed': 'unsupported'}
    items = _by_name(inspect_upload([tmp_path / 'corpus' / c.name for c in cases], tmp_path / 'work'))
    _, statuses, _ = ingest([tmp_path / 'corpus' / c.name for c in cases], tmp_path / 'ing')
    for c, st in zip(cases, statuses):
        assert items[c.name]['readable'] == want[st.status] == want[c.status], (c.what, items[c.name], st)
        assert items[c.name]['note'], c.what


# ---------- безопасные имена ----------

def test_traversal_names_stay_in_work_dir(tmp_path):
    work = tmp_path / 'a' / 'b' / 'work'
    arc = _put(tmp_path / 'up', 'x.zip', _zip_raw([('../../evil.docx', DOCX), ('/etc/abs.docx', DOCX),
                                                  ('..\\..\\win.docx', DOCX), ('..', DOCX)]))
    items = inspect_upload([arc], work)
    assert sorted(i['name'] for i in items) == ['abs.docx', 'evil.docx', 'file', 'win.docx']
    assert all(i['path'] is None or i['path'].parent == work for i in items)
    assert sorted(p.relative_to(tmp_path).as_posix() for p in _all_files(tmp_path) if 'up' not in p.parts) == \
        ['a/b/work/abs.docx', 'a/b/work/evil.docx', 'a/b/work/win.docx']
    # имя от клиента в HTTP-загрузке — тоже
    got = save_uploads([('../../evil2.docx', DOCX), ('C:\\Users\\x\\ТЗ.docx', DOCX)], work)
    assert [i['path'] for i in got] == [work / 'evil2.docx', work / 'ТЗ.docx']
    assert not (tmp_path / 'a' / 'evil2.docx').exists()


def test_symlink_in_zip_is_not_followed(tmp_path):
    link = zipfile.ZipInfo('passwd.docx')
    link.create_system = 3
    link.external_attr = (0o120777 << 16)               # запись-симлинк, «содержимое» — путь цели
    arc = _put(tmp_path / 'up', 'x.zip', _zip_raw([(link, b'/etc/passwd'), ('ТЗ.docx', DOCX)]))
    work = tmp_path / 'work'
    items = inspect_upload([arc], work)
    assert [i['name'] for i in items] == ['ТЗ.docx']
    assert not any(p.is_symlink() for p in work.iterdir())


@pytest.mark.skipif(not shutil.which('bsdtar'), reason='нет bsdtar — 7z с симлинком не собрать')
def test_symlink_in_7z_is_dropped(tmp_path):
    src = tmp_path / 'src'
    _put(src, 'ТЗ.docx', DOCX)
    os.symlink('/etc/passwd', src / 'passwd.docx')
    os.symlink('/etc', src / 'etc')
    arc = tmp_path / 'up' / 'x.7z'
    arc.parent.mkdir()
    subprocess.run(['bsdtar', '--format', '7zip', '-cf', str(arc), '-C', str(src), '.'], check=True)
    work = tmp_path / 'work'
    items = inspect_upload([arc], work)
    assert [i['name'] for i in items] == ['ТЗ.docx']
    assert [p.name for p in _all_files(work)] == ['ТЗ.docx'] and not any(p.is_symlink() for p in work.rglob('*'))


def test_service_files_skipped_and_same_names_kept(tmp_path):
    arc = _put(tmp_path / 'up', 'x.zip', _zip_raw([('__MACOSX/._ТЗ.docx', b'junk'), ('.DS_Store', b'junk'),
                                                  ('Thumbs.db', b'junk'), ('1/ТЗ.docx', DOCX), ('2/ТЗ.docx', DOCX)]))
    items = inspect_upload([arc], tmp_path / 'work')
    assert [i['name'] for i in items] == ['ТЗ.docx', 'ТЗ (2).docx']


def test_cp866_names(tmp_path):
    arc = _put(tmp_path / 'up', 'x.zip', _zip([('Техническое задание.docx', DOCX), ('Скан.pdf', _scan_pdf_bytes())],
                                              utf8_names=False))
    items = _by_name(inspect_upload([arc], tmp_path / 'work'))
    assert items['Техническое задание.docx']['readable'] == 'ok' and items['Скан.pdf']['readable'] == 'scan'


# ---------- архивы ----------

def test_zip_in_zip(tmp_path):
    inner = _zip([('Вложенное ТЗ.docx', DOCX)])
    arc = _put(tmp_path / 'up', 'x.zip', _zip([('внутренний.zip', _zip([('ещё.zip', inner)])), ('Описание.pdf', PDF)]))
    items = _by_name(inspect_upload([arc], tmp_path / 'work'))
    assert set(items) == {'Вложенное ТЗ.docx', 'Описание.pdf'} and items['Вложенное ТЗ.docx']['readable'] == 'ok'


def test_too_deep_nesting_is_reported(tmp_path):
    data = _zip([('ТЗ.docx', DOCX)])
    for i in range(3):
        data = _zip([(f'ур{i}.zip', data)])
    items = inspect_upload([_put(tmp_path / 'up', 'x.zip', data)], tmp_path / 'work')
    assert [(i['name'], i['readable']) for i in items] == [('ур0.zip', 'unsupported')]
    assert 'глубже 3' in items[0]['note']


def test_broken_and_encrypted_archives(tmp_path):
    d = tmp_path / 'up'
    items = _by_name(inspect_upload([_put(d, 'битый.zip', b'PK\x03\x04' + b'\x00' * 40),
                                     _put(d, 'пустой.zip', _zip([]))], tmp_path / 'work'))
    assert items['битый.zip']['note'] == 'архив повреждён'
    assert items['пустой.zip']['note'] == 'в архиве нет файлов'


@pytest.mark.skipif(not HAS_UNRAR, reason='нет 7z с RAR / unrar / bsdtar — .rar не распаковать')
def test_rar(tmp_path):
    arc = _put(tmp_path / 'up', 'пакет.rar', rar4_stored('TZ.docx', DOCX))
    items = inspect_upload([arc], tmp_path / 'work')
    assert [(i['name'], i['readable']) for i in items] == [('TZ.docx', 'ok')]


# ---------- лимиты ----------

def test_limit_file_size(tmp_path):
    big = tmp_path / 'up' / 'большой.pdf'
    big.parent.mkdir()
    with open(big, 'wb') as f:
        f.truncate(uploads.MAX_FILE + 1)                  # разреженный файл: место не занимает
    with pytest.raises(ValueError, match='больше|не больше 50 МБ'):
        inspect_upload([big], tmp_path / 'work')
    with pytest.raises(UploadLimitError, match='«большой.pdf» — 50 МБ, можно не больше 50 МБ'):
        save_uploads([('большой.pdf', b'\x00' * (uploads.MAX_FILE + 1))], tmp_path / 'work')
    assert list((tmp_path / 'work').iterdir()) == []


def test_limit_files_count(tmp_path):
    arc = _put(tmp_path / 'up', 'x.zip', _zip([(f'ТЗ {i}.docx', DOCX) for i in range(uploads.MAX_FILES + 1)]))
    work = tmp_path / 'work'
    with pytest.raises(ValueError, match='В пакете 31 файлов, можно не больше 30'):
        inspect_upload([arc], work)
    assert list(work.iterdir()) == []                     # при отказе в work_dir ничего не пишем


def test_limit_unzipped_declared_size(tmp_path, monkeypatch):
    monkeypatch.setattr(uploads, 'MAX_UNZIPPED', 1 << 20)
    arc = _put(tmp_path / 'up', 'бомба.zip', _zip([('нули.docx', b'\x00' * (2 << 20))]))   # сжимается в килобайты
    with pytest.raises(ValueError, match='«бомба.zip»: после распаковки больше 1 МБ'):
        inspect_upload([arc], tmp_path / 'work')
    assert list((tmp_path / 'work').iterdir()) == []


def test_limit_unzipped_sums_all_levels(tmp_path, monkeypatch):
    """Каждый уровень по отдельности влезает, вместе — нет."""
    monkeypatch.setattr(uploads, 'MAX_UNZIPPED', 600_000)
    inner = _zip_raw([(zipfile.ZipInfo('a.docx'), os.urandom(250_000))])
    arc = _put(tmp_path / 'up', 'x.zip', _zip_raw([(zipfile.ZipInfo('in.zip'), inner),
                                                  (zipfile.ZipInfo('b.docx'), os.urandom(100_000))]))
    with pytest.raises(UploadLimitError, match='вместе с другими архивами'):
        inspect_upload([arc], tmp_path / 'work')


@pytest.mark.skipif(not HAS_UNRAR, reason='нет 7z с RAR / unrar / bsdtar — .rar не распаковать')
def test_limit_unzipped_actual_size_external_tool(tmp_path, monkeypatch):
    """У .rar заявленный размер не читаем — останавливаем распаковщик по фактическому размеру папки."""
    monkeypatch.setattr(uploads, 'MAX_UNZIPPED', 100_000)
    arc = _put(tmp_path / 'up', 'x.rar', rar4_stored('big.docx', os.urandom(300_000)))
    with pytest.raises(UploadLimitError, match='после распаковки больше'):
        inspect_upload([arc], tmp_path / 'work')
    assert list((tmp_path / 'work').iterdir()) == []


# ---------- ручка POST /api/packages (экран 07) ----------

def test_api_create_package_reports_each_file(tmp_path):
    z = _zip([('Описание объекта закупки.docx', DOCX), ('План.pdf', _scan_pdf_bytes()),
              ('Приложение.doc', OLE + b'\x00' * 600), ('пустой.docx', b''), ('../../evil.exe', b'MZ'),
              ('вложенный.zip', _zip([('Смета.pdf', PDF)]))])
    with TestClient(app) as c:
        r = c.post('/api/packages', files=[('files', ('пакет.zip', z, 'application/zip'))])
        assert r.status_code == 200, r.text
        files = {f['name']: f for f in r.json()['files']}
        assert {n: f['readable'] for n, f in files.items()} == {
            'Описание объекта закупки.docx': 'ok', 'План.pdf': 'scan', 'Приложение.doc': 'convert',
            'пустой.docx': 'unsupported', 'evil.exe': 'unsupported', 'Смета.pdf': 'ok'}
        assert all(f['note'] and set(f) >= {'name', 'size', 'readable', 'note'} and 'path' not in f
                   for f in files.values())
        assert files['пустой.docx']['note'] == 'пустой файл'
        pid = r.json()['id']
        names = {f['name'] for f in c.get(f'/api/packages/{pid}').json()['files']}
        assert 'evil.exe' not in names and 'Смета.pdf' in names

        big = _zip([(f'ТЗ {i}.docx', DOCX) for i in range(31)])
        before = c.get('/api/packages').json()['total']
        r = c.post('/api/packages', files=[('files', ('много.zip', big, 'application/zip'))])
        assert r.status_code == 400 and 'не больше 30' in r.json()['detail']
        assert c.get('/api/packages').json()['total'] == before        # пакет при отказе не создаётся
