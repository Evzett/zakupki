"""ZAKUP-88: разбор «грязной» выгрузки ЕИС — битые и пустые файлы, архивы, сканы, пароль, .doc, cp1251, обрыв связи.

Корпус синтетический (tests/dirty_corpus.py), файлы заказчика не нужны. Ожидание по каждому файлу: понятный
статус и примечание, пакет проверяется по остальным файлам, прогон не падает. Известные недоработки чужих
модулей — xfail(strict=True) с владельцем; список — docs/eis-coverage.md.
"""
import atexit
import re
import shutil
import tempfile
import warnings
from pathlib import Path

import httpx
import pytest

from dirty_corpus import TZ_LINES, _docx_bytes, build, rar4_stored
from reviser.eis.client import EisClient
from reviser.eis.download import download_all, import_dir, unpack
from reviser.eis.parse import Notice
from reviser.eis.store import connect, upsert_notice
from reviser.ingest import ingest

warnings.filterwarnings('ignore', category=FutureWarning)

_DIR = Path(tempfile.mkdtemp(prefix='dirty_corpus_'))
atexit.register(shutil.rmtree, _DIR, True)
CORPUS = _DIR / 'corpus'
CASES = build(CORPUS)
DOCS = [c for c in CASES if c.status != 'archive']
ARCH = [c for c in CASES if c.status == 'archive']
HAS_UNRAR = bool(shutil.which('7z') or shutil.which('7za') or shutil.which('unrar') or shutil.which('bsdtar'))

# известные недоработки: имя файла -> (владелец, причина)
KNOWN = {
    '16_обрезанный.doc': ('Артём', 'LibreOffice открывает обрезанный .doc как простой текст: в проверку идёт мусор '
                                   'со статусом converted'),
}


@pytest.fixture(scope='module')
def ingested(tmp_path_factory):
    files = [CORPUS / c.name for c in DOCS if not c.skip]
    segs, statuses, review_src = ingest(files, tmp_path_factory.mktemp('work'))
    return segs, {s.name: s for s in statuses}, review_src


def _params(cases):
    out = []
    for c in cases:
        marks = [pytest.mark.skip(reason=c.skip)] if c.skip else []
        if c.name in KNOWN:
            marks.append(pytest.mark.xfail(strict=True, reason='{}: {}'.format(*KNOWN[c.name])))
        out.append(pytest.param(c, id=c.name, marks=marks))
    return out


@pytest.mark.parametrize('case', _params(DOCS))
def test_file_status_is_clear(ingested, case):
    _, st, _ = ingested
    s = st[case.name]
    assert s.status == case.status, (case.what, s)
    if case.note:
        assert case.note in s.note, (case.what, s.note)
    if s.status != 'parsed' or case.note:
        assert s.note, f'нет примечания: {case.what}'
    assert not re.match(r'^\w+(Error|Exception): ', s.note), f'вместо причины — имя исключения: {s.note}'
    if s.status in ('parsed', 'converted'):
        assert s.segments > 0


def test_every_file_gets_exactly_one_status(ingested):
    _, st, review_src = ingested
    assert set(st) == {c.name for c in DOCS if not c.skip}
    assert all(st[n].status in ('parsed', 'converted') for n in review_src)    # рецензия — только по прочитанным


def test_cp1251_rtf_text_is_cyrillic(ingested):
    segs, st, _ = ingested
    if st['12_cp1251.rtf'].status != 'converted':
        pytest.skip('нет LibreOffice')
    texts = [s.text for s in segs if s.file == '12_cp1251.rtf']
    assert TZ_LINES[0] in texts and any('20 календарных дней' in s.norm for s in segs if s.file == '12_cp1251.rtf')


def test_pipeline_runs_on_dirty_package_and_checks_the_rest(tmp_path):
    """Весь конвейер без LLM по пакету со всеми файлами (и архивами как есть): не падает, у каждого файла статус,
    противоречие между двумя исправными файлами найдено."""
    from reviser.pipeline import run
    files = sorted(CORPUS.iterdir())
    job = run(files, tmp_path / 'out', use_llm=False, norms_online=False)
    assert job.stage == 'done'
    assert [f.name for f in job.files] == [p.name for p in files]
    by = {f.name: f for f in job.files}
    assert by['01_ТЗ_нормальное.docx'].status == 'parsed' and by['02_ТЗ_текстовый.pdf'].status == 'parsed'
    assert all(by[c.name].status == 'failed' and 'архив' in by[c.name].note for c in ARCH)
    assert job.requirements
    warranty = [f for f in job.findings if 'гарантийный' in f.title.lower()]
    assert warranty and {'01_ТЗ_нормальное.docx', '02_ТЗ_текстовый.pdf'} <= {e.file for e in warranty[0].evidence}
    assert (tmp_path / 'out' / 'result.json').exists() and Path(job.downloads['report_docx']).exists()


# ---------- архивы: загрузчик ЕИС и загрузка пакета ----------

REG = '0119200000126000088'


def test_eis_import_unpacks_nested_rar_cp866_and_batch_checks(tmp_path):
    """Выгрузка как у загрузчика ЕИС: каталог, распаковка (архив в архиве, rar, имена cp866), пакетная проверка."""
    from reviser.eis.batch import check_all
    src = tmp_path / 'src' / f'закупка {REG}'
    shutil.copytree(CORPUS, src)
    root = tmp_path / 'eis'
    db = connect(root)
    assert import_dir(db, tmp_path / 'src', root=root, log=lambda *_: None) == 1
    files = {r['name']: dict(r) for r in db.execute('select * from files where reg_number=?', (REG,))}
    assert files['ТЗ_насос.docx']['is_tz'] == 1 and files['ТЗ_насос.docx']['from_archive'] == '20_архив_cp866.zip'
    assert files['ТЗ_вложенное.docx']['from_archive'] == 'внутренний.zip'          # архив в архиве распакован
    assert files['23_битый.zip']['status'] == 'failed' and files['23_битый.zip']['error']
    if HAS_UNRAR:
        assert files['TZ_rar.docx']['is_tz'] == 1
    else:
        assert files['22_архив.rar']['status'] == 'failed' and '7-Zip' in files['22_архив.rar']['error']

    s = check_all(db, use_llm=False, norms_online=False, root=root, log=lambda *_: None)
    assert s == {'checked': 1, 'failed': 0, 'cost_rub': 0.0}
    run = dict(db.execute('select * from runs where reg_number=?', (REG,)).fetchone())

    # ВРЕМЕННАЯ ДИАГНОСТИКА (убрать): печатаем статус каждого проверяемого файла в batch-пути
    from reviser.pipeline import run as _run
    import shutil as _sh
    _paths = [Path(r[0]) for r in db.execute(
        'select path from files where reg_number=? and is_tz=1 and status="ok"', (REG,))]
    _job = _run(_paths, tmp_path / 'diag', use_llm=False, norms_online=False)
    print('DIAG soffice=', _sh.which('soffice') or _sh.which('libreoffice'), 'HAS_UNRAR=', HAS_UNRAR)
    print('DIAG is_tz_ok=', len(_paths), 'run.parsed=', run['parsed'], 'scans=', run['scans'], 'failed=', run['failed'])
    for _f in _job.files:
        print(f'DIAG {_f.status:16} {_f.name:28} {_f.note}')

    assert run['status'] == 'done' and run['parsed'] >= 8 and run['scans'] >= 3 and run['failed'] >= 5
    assert run['findings'] >= 1


@pytest.mark.xfail(strict=True, reason='Миша: reviser/eis/stats.py не показывает покрытие разбора '
                                       '(разобрано / скан / ошибка и причины) — runs.parsed/scans/failed не агрегируются')
def test_eis_stats_show_parse_coverage(tmp_path):
    from reviser.eis.batch import check_all
    from reviser.eis.stats import compute, to_markdown
    src = tmp_path / 'src' / REG
    src.mkdir(parents=True)
    for n in ('01_ТЗ_нормальное.docx', '08_скан.pdf', '05_обрезанный.docx'):
        shutil.copy(CORPUS / n, src / n)
    root = tmp_path / 'eis'
    db = connect(root)
    import_dir(db, tmp_path / 'src', root=root, log=lambda *_: None)
    check_all(db, use_llm=False, norms_online=False, root=root, log=lambda *_: None)
    s = compute(db)
    assert s['parse'] == {'parsed': 1, 'scans': 1, 'failed': 1}
    assert 'скан' in to_markdown(s).lower()


def test_unpack_rar():
    if not HAS_UNRAR:
        pytest.skip('нет 7z / unrar / bsdtar — .rar не распаковать (в отчёте: пометка)')
    d = _DIR / 'rar'
    out = unpack(CORPUS / '22_архив.rar', d)
    assert [p.name for p in out] == ['TZ_rar.docx']
    _, st, _ = ingest(out, d / 'work')
    assert st[0].status == 'parsed' and st[0].segments > 0


def test_upload_zip_cp866_names(tmp_path):
    from reviser.packages import accept_files
    saved, rejected = accept_files(tmp_path, [('a.zip', (CORPUS / '20_архив_cp866.zip').read_bytes()),
                                              ('b.zip', (CORPUS / '23_битый.zip').read_bytes())])
    assert sorted(p.name for p in saved) == ['Скан_сертификата.pdf', 'ТЗ_насос.docx']
    assert rejected == [{'name': 'b.zip', 'size': 44, 'readable': 'unsupported', 'note': 'архив повреждён'}]


def test_upload_nested_zip(tmp_path):            # ZAKUP-88-2, закрыт в ZAKUP-99 (reviser/uploads.py)
    from reviser.packages import accept_files
    saved, rejected = accept_files(tmp_path, [('a.zip', (CORPUS / '21_архив_в_архиве.zip').read_bytes())])
    assert 'ТЗ_вложенное.docx' in [p.name for p in saved], rejected


def test_upload_rar(tmp_path):                   # ZAKUP-88-3, закрыт в ZAKUP-99 (reviser/uploads.py)
    if not HAS_UNRAR:
        pytest.skip('нет 7z / unrar / bsdtar — .rar не распаковать')
    from reviser.packages import accept_files
    saved, rejected = accept_files(tmp_path, [('a.rar', rar4_stored('TZ.docx', _docx_bytes()))])
    assert [p.name for p in saved] == ['TZ.docx'], rejected


# ---------- обрыв связи посреди скачивания ----------

PAYLOAD = bytes(range(256)) * 1024          # 256 КБ
CD = "attachment; filename*=UTF-8''%D0%A2%D0%97.pdf"   # «ТЗ.pdf», как отдаёт ЕИС


class _Broken(httpx.SyncByteStream):
    """Поток, который отдаёт `cut` байт и рвётся (как обрыв TCP посреди ответа)."""
    def __init__(self, data: bytes, cut: int):
        self.data, self.cut = data, cut

    def __iter__(self):
        yield self.data[:self.cut]
        raise httpx.ReadError('Connection reset by peer')


def _server(state: dict, ranges: bool = True):
    def h(req: httpx.Request):
        state['calls'].append(req.headers.get('range'))
        if state['break_left'] > 0:
            state['break_left'] -= 1
            return httpx.Response(200, headers={'content-length': str(len(PAYLOAD)),
                                                'content-disposition': CD},
                                  stream=_Broken(PAYLOAD, 2 * 65536))
        rng = req.headers.get('range')
        if rng and ranges:
            start = int(rng.split('=')[1].rstrip('-'))
            return httpx.Response(206, content=PAYLOAD[start:],
                                  headers={'content-range': f'bytes {start}-{len(PAYLOAD) - 1}/{len(PAYLOAD)}',
                                           'content-disposition': CD})
        return httpx.Response(200, content=PAYLOAD, headers={'content-disposition': CD})
    return h


def _cli(h, **kw):
    return EisClient(transport=httpx.MockTransport(h), sleep=lambda s: None, delay=0, **kw)


@pytest.mark.parametrize('ranges', [True, False], ids=['range-докачка', 'без-range-заново'])
def test_stream_break_resumes_within_run(tmp_path, ranges):
    st = {'calls': [], 'break_left': 1}
    path, n = _cli(_server(st, ranges)).download('https://zakupki.gov.ru/f', tmp_path, 'x.pdf')
    assert path == tmp_path / 'ТЗ.pdf' and path.read_bytes() == PAYLOAD and n == len(PAYLOAD)
    assert st['calls'] == [None, 'bytes=131072-']                       # вторая попытка — с места обрыва
    assert not list(tmp_path.glob('*.part'))


def test_stream_break_leaves_no_file_then_next_run_downloads(tmp_path):
    """Связь рвётся на всех попытках: ни итогового файла, ни .part; закупка partial. Повторный запуск — докачивает."""
    root = tmp_path / 'eis'
    db = connect(root)
    upsert_notice(db, Notice(reg_number=REG, url=f'https://zakupki.gov.ru/x?regNumber={REG}', published='01.12.2026'))
    db.execute('insert into links values(?,?,?,?)', (REG, 'U1', 'ТЗ.pdf', 'https://zakupki.gov.ru/f?uid=U1'))
    db.commit()
    st = {'calls': [], 'break_left': 99}
    s = download_all(_cli(_server(st), retries=3), db, root=root, log=lambda *_: None)
    folder = root / 'packages' / REG
    assert s['files_failed'] == 1 and s['notices_partial'] == 1 and len(st['calls']) == 3
    assert list(folder.iterdir()) == []                                 # ни ТЗ.pdf, ни ТЗ.pdf.part
    assert db.execute('select status from files where uid="U1"').fetchone()[0] == 'failed'

    st['break_left'] = 0
    s2 = download_all(_cli(_server(st)), db, root=root, log=lambda *_: None)
    assert s2['downloaded'] == 1 and s2['errors'] == 0
    assert (folder / 'ТЗ.pdf').read_bytes() == PAYLOAD and not list(folder.glob('*.part'))
    assert db.execute('select status from notices where reg_number=?', (REG,)).fetchone()[0] == 'downloaded'


def test_coverage_script_on_synthetic_corpus(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location('eis_coverage', Path(__file__).parents[1] / 'scripts' / 'eis_coverage.py')
    cov = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cov)
    rows = cov.scan(CORPUS)
    got = {r['path']: r['category'] for r in rows}
    for c in CASES:
        if not c.skip and c.name not in KNOWN:
            assert got[c.name] == c.category, (c.name, got[c.name])
    assert got['21_архив_в_архиве.zip/внутренний.zip/ТЗ_вложенное.docx'] == 'разобран'
    md = cov.to_markdown(rows)
    assert '| Всего документов |' in md and 'пустой файл' in md
    assert cov.main([str(tmp_path / 'нет')]) == 2
