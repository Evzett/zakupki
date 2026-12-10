"""ZAKUP-82: загрузчик ЕИС без сети — лимит запросов, повторы, resume, SHA-256, место на диске, журнал, XML."""
import json
import zipfile

import httpx
import pytest

from reviser.eis import disk
from reviser.eis.client import EisClient, TooLarge
from reviser.eis.download import download_all
from reviser.eis.ftp import import_xml, in_period
from reviser.eis.parse import Notice, parse_notice_xml
from reviser.eis.store import connect, upsert_notice

REG1, REG2 = '0119200000126000001', '0119200000126000002'


def client(handler, sleeps=None, **kw):
    rec = sleeps if sleeps is not None else []
    return EisClient(transport=httpx.MockTransport(handler), sleep=rec.append, **kw)


def test_throttle_one_request_per_second():
    sleeps = []
    cli = client(lambda r: httpx.Response(200, text='ok'), sleeps)
    for _ in range(3):
        cli.get('/x')
    assert cli.requests == 3
    assert len(sleeps) == 2 and all(0.9 < s <= 1.0 for s in sleeps)   # между запросами ≈ 1 с


def test_retry_with_backoff_then_ok_and_retry_after():
    calls, sleeps = [], []

    def h(r):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(503)
        if len(calls) == 2:
            return httpx.Response(429, headers={'Retry-After': '7'})
        return httpx.Response(200, text='ok')
    cli = client(h, sleeps, delay=0)
    assert cli.get('/x').text == 'ok'
    pauses = [s for s in sleeps if s > 0]
    assert 1.7 < pauses[0] < 2.3 and pauses[1] == 7.0                   # 2 с с разбросом, затем Retry-After


def test_no_retry_on_404_and_gives_up_after_retries():
    calls = []

    def h(r):
        calls.append(1)
        return httpx.Response(404)
    with pytest.raises(RuntimeError, match='404'):
        client(h, delay=0).get('/x')
    assert len(calls) == 1
    calls.clear()
    with pytest.raises(RuntimeError, match='3 попыток'):
        client(lambda r: (calls.append(1), httpx.Response(502))[1], delay=0, retries=3).get('/x')
    assert len(calls) == 3


def test_download_too_large_leaves_nothing(tmp_path):
    cli = client(lambda r: httpx.Response(200, content=b'x' * 2000), delay=0)
    with pytest.raises(TooLarge):
        cli.download('https://zakupki.gov.ru/f', tmp_path, 'a.pdf', max_bytes=1000)
    assert list(tmp_path.iterdir()) == []                              # ни файла, ни .part
    path, n = cli.download('https://zakupki.gov.ru/f', tmp_path, 'a.pdf')
    assert path == tmp_path / 'a.pdf' and n == 2000


def _docs_page(*uids):
    return ''.join(f'<a href="https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid={u}" '
                   f'title="{u}.docx">{u}</a>' for u in uids)


def _catalog(root, *regs):
    db = connect(root)
    for i, reg in enumerate(regs):
        upsert_notice(db, Notice(reg_number=reg, url=f'https://zakupki.gov.ru/epz/order/notice/ea20/view/common-info.html?regNumber={reg}',
                                 published=f'0{i + 1}.12.2026'))
    db.commit()
    return db


def test_download_resume_dedup_and_log(tmp_path):
    root = tmp_path / 'eis'
    db = _catalog(root, REG1, REG2)
    broken = {'on': True}
    content = {'A1': b'tz-1', 'A2': b'common', 'B1': b'common', 'B2': b'tz-2'}

    def h(r):
        if 'documents.html' in str(r.url):
            reg = r.url.params['regNumber']
            return httpx.Response(200, text=_docs_page(*(('A1', 'A2') if reg == REG1 else ('B1', 'B2'))))
        uid = r.url.params['uid']
        if uid == 'B2' and broken['on']:
            return httpx.Response(503)
        return httpx.Response(200, content=content[uid],
                              headers={'content-disposition': f'attachment; filename="{uid}.docx"'})
    s = download_all(client(h, delay=0, retries=2), db, root=root, log=lambda *_: None)
    assert s['downloaded'] == 3 and s['files_failed'] == 1 and s['notices_partial'] == 1
    st = dict(db.execute('select reg_number, status from notices').fetchall())
    assert st == {REG1: 'downloaded', REG2: 'partial'}
    assert (root / 'packages' / REG1 / 'A1.docx').read_bytes() == b'tz-1'
    # одинаковый файл в двух закупках — один экземпляр на диске (жёсткая ссылка), раскладка по номерам сохранена
    a2, b1 = root / 'packages' / REG1 / 'A2.docx', root / 'packages' / REG2 / 'B1.docx'
    assert a2.samefile(b1) and s['bytes_saved'] == len(b'common')
    log = open(s['log'], encoding='utf-8').read()
    assert 'ИТОГ: скачано 3' in log and 'ошибки 1' in log and f'error {REG2} B2.docx' in log

    broken['on'] = False                                               # повторный запуск: только недокачанное
    s2 = download_all(client(h, delay=0), db, root=root, log=lambda *_: None)
    assert s2['downloaded'] == 1 and s2['skipped_existing'] == 1 and s2['errors'] == 0
    assert db.execute('select status from notices where reg_number=?', (REG2,)).fetchone()[0] == 'downloaded'
    last = json.loads((root / 'logs' / 'last_download.json').read_text(encoding='utf-8'))
    assert last['downloaded'] == 1 and last['skipped'] == 1
    from reviser.eis.stats import download_report
    assert 'Итого: скачано 4' in download_report(db, root)


def test_too_large_marked_and_not_retried(tmp_path):
    root = tmp_path / 'eis'
    db = _catalog(root, REG1)
    db.execute('insert into links values(?,?,?,?)', (REG1, 'BIG', 'чертежи.pdf', 'https://zakupki.gov.ru/f?uid=BIG'))
    db.commit()
    h = lambda r: httpx.Response(200, content=b'x' * 3000, headers={'content-length': '3000'})  # noqa: E731
    s = download_all(client(h, delay=0), db, root=root, log=lambda *_: None, max_mb=0.001)
    assert s['skipped_too_large'] == 1 and s['skipped'] == 1
    assert db.execute('select status from files').fetchone()[0] == 'skipped_too_large'
    assert not list((root / 'packages' / REG1).iterdir())


def test_disk_check_refuses_and_stops(tmp_path, monkeypatch):
    root = tmp_path / 'eis'
    db = _catalog(root, REG1, REG2)
    monkeypatch.setattr(disk, 'free_bytes', lambda root: 1 * 2**30)    # свободен 1 ГБ
    est = disk.estimate(db, root, target_files=100_000)
    assert est['pending'] == 2 and not est['fits'] and not est['target_fits']
    assert 100 < est['target_gb'] < 200                               # ориентир 100 тыс. файлов ≈ 150 ГБ
    with pytest.raises(SystemExit, match='Мало места'):
        download_all(client(lambda r: httpx.Response(500)), db, root=root, log=lambda *_: None)
    s = download_all(client(lambda r: httpx.Response(500)), db, root=root, log=lambda *_: None, force=True)
    assert 'меньше 5 ГБ' in s['stopped'] and s['notices_failed'] == 0  # с --force — сразу стоп по min_free_gb


NOTICE_XML = '''<?xml version="1.0" encoding="UTF-8"?>
<ns2:export xmlns:ns2="http://zakupki.gov.ru/oos/export/1" xmlns="http://zakupki.gov.ru/oos/types/1">
 <ns2:epNotificationEF2020>
  <commonInfo><purchaseNumber>{reg}</purchaseNumber><publishDTInEIS>2026-11-20T10:00:00+07:00</publishDTInEIS>
   <href>https://zakupki.gov.ru/epz/order/notice/ea20/view/common-info.html?regNumber={reg}</href>
   <placingWayInfo><code>EAP20</code><name>Электронный аукцион</name></placingWayInfo>
   <purchaseObjectInfo>Капитальный ремонт котельной</purchaseObjectInfo></commonInfo>
  <purchaseResponsibleInfo><responsibleOrgInfo><fullName>КГКУ «УКС»</fullName></responsibleOrgInfo></purchaseResponsibleInfo>
  <notificationInfo><contractConditionsInfo><maxPriceInfo><maxPrice>{price}</maxPrice></maxPriceInfo></contractConditionsInfo>
   <purchaseObjectsInfo><KTRU><OKPDCode>41.20.40.300</OKPDCode></KTRU></purchaseObjectsInfo></notificationInfo>
  <attachmentsInfo>
   <attachmentInfo><publishedContentId>AB12</publishedContentId><fileName>ТЗ.docx</fileName>
    <url>https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=AB12</url></attachmentInfo>
   <attachmentInfo><publishedContentId>AB12</publishedContentId><fileName>ТЗ.docx</fileName>
    <url>https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=AB12</url></attachmentInfo>
  </attachmentsInfo>
 </ns2:epNotificationEF2020>
</ns2:export>'''


def test_parse_notice_xml():
    n, files = parse_notice_xml(NOTICE_XML.format(reg=REG1, price='1500000.50').encode())
    assert n.reg_number == REG1 and n.price == 1500000.5 and n.published == '20.11.2026'
    assert n.object == 'Капитальный ремонт котельной' and n.customer == 'КГКУ «УКС»'
    assert n.method == '44-ФЗ Электронный аукцион' and n.extra['ОКПД2'] == '41.20.40.300'
    assert files == [{'uid': 'AB12', 'name': 'ТЗ.docx',
                      'url': 'https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=AB12'}]
    assert parse_notice_xml(b'<protocol/>') == (None, []) and parse_notice_xml(b'not xml') == (None, [])


def test_import_xml_filters_and_feeds_download(tmp_path):
    arc = tmp_path / 'notification_Krasnojarskij_kraj_2026110100_2026120100_001.xml.zip'
    with zipfile.ZipFile(arc, 'w') as z:
        z.writestr('a.xml', NOTICE_XML.format(reg=REG1, price='1500000'))
        z.writestr('b.xml', NOTICE_XML.format(reg=REG2, price='100000'))   # дешевле 500 тыс. — отсев
    root = tmp_path / 'eis'
    db = connect(root)
    st = import_xml(db, [tmp_path], min_price=500_000, okpd=('41.20',), log=lambda *_: None)
    assert st['notices'] == 1 and st['filtered'] == 1 and st['links'] == 1
    assert import_xml(db, [arc], okpd=('25.21',), log=lambda *_: None)['filtered'] == 2
    seen = []

    def h(r):
        seen.append(str(r.url))
        return httpx.Response(200, content=b'tz')
    s = download_all(client(h, delay=0), db, root=root, log=lambda *_: None)
    assert s['downloaded'] == 1 and not any('documents.html' in u for u in seen)  # по ссылкам из XML
    assert (root / 'packages' / REG1 / 'ТЗ.docx').exists()


def test_ftp_archive_period():
    name = 'notification_Krasnojarskij_kraj_2025010100_2025020100_001.xml.zip'
    assert in_period(name, '01.01.2025', '09.12.2026')
    assert not in_period(name, '01.03.2025', '')
    assert not in_period(name, '', '31.12.2024')
    assert in_period('readme.zip', '01.01.2025')


def test_rar5_second_attempt(monkeypatch, tmp_path):
    """-trar у 7-Zip — только RAR4; для RAR5 нужен второй заход с -trar5 (выгрузка ЕИС 11.12: 104 архива)."""
    from reviser.eis import download
    monkeypatch.setattr(download, 'find_7z', lambda: '7z')
    monkeypatch.setattr(download, '_7z_formats', lambda exe: frozenset({'rar', 'rar5', '7z'}))
    monkeypatch.setattr(download.shutil, 'which', lambda name: None)
    cmds = download._unpack_cmds(tmp_path / 'a.rar', tmp_path / 'out')
    assert [c[3] for c in cmds] == ['-trar', '-trar5']
    assert [c[3] for c in download._unpack_cmds(tmp_path / 'a.7z', tmp_path / 'out')] == ['-t7z']


def test_doc_conversion_uses_own_profile(monkeypatch, tmp_path):
    """Параллельные конвертации .doc с общим профилем LibreOffice падают — у каждой свой профиль."""
    from reviser import ingest
    calls = []
    monkeypatch.setattr(ingest, 'find_soffice', lambda: 'soffice')
    monkeypatch.setattr(ingest.subprocess, 'run', lambda cmd, **kw: calls.append(cmd))
    ingest.convert_doc(tmp_path / 'a.doc', tmp_path)
    assert any(a.startswith('-env:UserInstallation=') for a in calls[0])
