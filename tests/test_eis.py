"""Загрузчик ЕИС без сети: разбор страниц, архивы, дедупликация, статистика."""
import zipfile

from reviser.eis.download import import_dir, is_tz, register_file, unpack
from reviser.eis.parse import documents_url, parse_documents, parse_search, total_pages
from reviser.eis.stats import compute, to_markdown
from reviser.eis.store import connect

# Упрощённая разметка карточки результата поиска ЕИС (те же классы, что на сайте).
SEARCH = '''
<div class="search-registry-entry-block box-shadow-search-input">
 <div class="registry-entry__header-top__title text-truncate">44-ФЗ Электронный аукцион</div>
 <div class="registry-entry__header-mid__number"><a href="/epz/order/notice/ea20/view/common-info.html?regNumber=0119200000126000001">№ 0119200000126000001</a></div>
 <div class="registry-entry__header-mid__title">Подача заявок</div>
 <div class="registry-entry__body-title">Объект закупки</div><div class="registry-entry__body-value">Капитальный ремонт котельной</div>
 <div class="registry-entry__body-title">Заказчик</div><div class="registry-entry__body-href"><a href="/epz/organization/view/info.html?organizationCode=1">КГКУ &laquo;УКС&raquo;</a></div>
 <div class="price-block__value">1&nbsp;234&nbsp;567,89 ₽</div>
 <div class="data-block__title">Размещено</div><div class="data-block__value">01.12.2026</div>
 <div class="data-block__title">Обновлено</div><div class="data-block__value">02.12.2026</div>
</div>
<div class="search-registry-entry-block box-shadow-search-input">
 <div class="registry-entry__header-mid__number"><a href="/epz/order/notice/zk20/view/common-info.html?regNumber=0119300000126000002">№ 2</a></div>
</div>
<ul class="pages"><li><a data-pagenumber="1">1</a></li><li><a data-pagenumber="7">7</a></li></ul>
'''
DOCS = '''
<a href="https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=AB12" title="Описание объекта закупки.docx">Описание…</a>
<a title="Проект контракта.docx" href="https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=CD34">Проект</a>
<a href="https://zakupki.gov.ru/44fz/filestore/public/1.0/download/priz/file.html?uid=AB12" title="Описание объекта закупки.docx">повтор</a>
'''


def test_parse_search():
    ns = parse_search(SEARCH)
    assert [n.reg_number for n in ns] == ['0119200000126000001', '0119300000126000002']
    n = ns[0]
    assert n.method == '44-ФЗ Электронный аукцион' and n.stage == 'Подача заявок'
    assert n.object == 'Капитальный ремонт котельной' and n.customer == 'КГКУ «УКС»'
    assert n.price == 1234567.89 and n.published == '01.12.2026' and n.updated == '02.12.2026'
    assert total_pages(SEARCH) == 7
    assert documents_url(n.url).endswith('/ea20/view/documents.html?regNumber=0119200000126000001')


def test_parse_documents_dedup():
    fs = parse_documents(DOCS)
    assert [(f['uid'], f['name']) for f in fs] == [('AB12', 'Описание объекта закупки.docx'), ('CD34', 'Проект контракта.docx')]


def test_tz_filter():
    assert is_tz('Описание объекта закупки.docx') and is_tz('Приложение 2 к ТЗ Котельная.doc')
    assert not is_tz('Обоснование НМЦК.xlsx') and not is_tz('Проект контракта.docx') and not is_tz('Обоснование начальной цены.pdf')


def test_zip_cp866_names_and_dedup(tmp_path):
    arc = tmp_path / 'docs.zip'
    with zipfile.ZipFile(arc, 'w') as z:
        z.writestr('AA.docx', b'x')
    # имя в cp866 без UTF-8 флага, как пишет архиватор Windows
    arc.write_bytes(arc.read_bytes().replace(b'AA.docx', 'ТЗ.docx'.encode('cp866')))
    assert [p.name for p in unpack(arc, tmp_path / 'out')] == ['ТЗ.docx']
    db = connect(tmp_path / 'eis')
    (tmp_path / 'a.docx').write_bytes(b'same'); (tmp_path / 'b.docx').write_bytes(b'same')
    assert register_file(db, 'R', 'u1', tmp_path / 'a.docx') == 'ok'
    assert register_file(db, 'R', 'u2', tmp_path / 'b.docx') == 'duplicate'


def test_import_and_stats(tmp_path):
    src = tmp_path / 'src' / 'Закупка 0119200000126000001'
    src.mkdir(parents=True)
    (src / 'Описание объекта закупки.docx').write_bytes(b'1')
    root = tmp_path / 'eis'
    db = connect(root)
    assert import_dir(db, tmp_path / 'src', root, log=lambda *_: None) == 1
    db.execute("update notices set customer='КГКУ', published='01.12.2026'")
    db.execute("insert into runs(reg_number,status,mode,files_in,findings,cost_rub,seconds) values('0119200000126000001','done','rules',1,2,0,3)")
    db.executemany('insert into findings values(?,?,?,?,?,?,?,?)', [
        ('0119200000126000001', 'F1', 'unit_mismatch', 'error', 'solver', 't', 'a', 1),
        ('0119200000126000001', 'F2', 'norm_status', 'error', 'norm_checker', 't', 'a', 0)])
    db.execute("insert into norms values('0119200000126000001','СНиП 41-01-2003','SNIP','replaced','СП 60.13330.2020')")
    s = compute(db, min_customer=1)
    assert s['checked'] == 1 and s['with_errors_pct'] == 100.0 and s['findings_per_package'] == 2
    assert {t['type'] for t in s['types']} == {'unit_mismatch', 'norm_status'}
    assert s['old_norms']['top'][0]['replaced_by'] == 'СП 60.13330.2020'
    assert s['months'] == [{'month': '2026-12', 'checked': 1, 'share_pct': 100.0}]
    assert 'СНиП 41-01-2003' in to_markdown(s)
