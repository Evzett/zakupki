"""Жёсткое тестирование всего созданного флоу: ZAKUP-89 (правки), ZAKUP-83 (ЕИС),
ZAKUP-64 (дедлайн/откат/офлайн), ZAKUP-20 (сверка с ГОСТ/СП) и сквозной прогон пайплайна."""
from __future__ import annotations

import json
import time
import zipfile

import pytest
from docx import Document
from docx.oxml.ns import qn

from reviser.contracts import JobResult, Loc, NormRef, Requirement, Segment


# ───────────────────────── ZAKUP-89: правки замены НПА ─────────────────────────
from reviser import fix as fixmod
from reviser.fix import apply_fixes, build_fixes, replacement_for


def _para_counts(doc, i=0):
    p = doc.paragraphs[i]._p
    return len(p.findall(qn('w:ins'))), len(p.findall(qn('w:del')))


def test_fix_two_norms_same_paragraph_both_survive():
    doc = Document()
    doc.add_paragraph('Применять СНиП 41-01-2003 и СНиП 23-01-99 одновременно.')
    seg = Segment(segment_id='f#p0', file='tz.docx', loc=Loc(kind='para', para=0),
                  text='Применять СНиП 41-01-2003 и СНиП 23-01-99 одновременно.')
    norms = [NormRef(code='СНиП 41-01-2003', type='SNIP', status='cancelled', mentions=['f#p0'], raw=['СНиП 41-01-2003']),
             NormRef(code='СНиП 23-01-99', type='SNIP', status='cancelled', mentions=['f#p0'], raw=['СНиП 23-01-99'])]
    n = apply_fixes(doc, build_fixes(norms, [seg]), [seg])
    ins, dele = _para_counts(doc)
    assert n == 2 and ins == 2 and dele == 2


def test_fix_code_split_across_runs():
    doc = Document()
    p = doc.add_paragraph()
    for chunk in ('по ', 'СНиП ', '41-01', '-2003', ' проект'):   # код разбит на прогоны
        p.add_run(chunk)
    seg = Segment(segment_id='f#p0', file='t.docx', loc=Loc(kind='para', para=0), text=p.text)
    norms = [NormRef(code='СНиП 41-01-2003', type='SNIP', status='cancelled', mentions=['f#p0'], raw=['СНиП 41-01-2003'])]
    assert apply_fixes(doc, build_fixes(norms, [seg]), [seg]) == 1
    assert _para_counts(doc) == (1, 1)


def test_fix_noop_when_replacement_equals_code():
    n = NormRef(code='СП 60.13330.2020', type='SP', status='replaced', replaced_by='СП 60.13330.2020')
    assert replacement_for(n) is None


def test_fix_missing_old_in_paragraph_counts_zero():
    doc = Document()
    doc.add_paragraph('Текст без упоминания норматива.')
    seg = Segment(segment_id='f#p0', file='t.docx', loc=Loc(kind='para', para=0), text='другой текст')
    # фикс ссылается на старое обозначение, которого в абзаце нет
    from reviser.fix import Fix
    assert apply_fixes(doc, [Fix(segment_id='f#p0', old='СНиП 41-01-2003', new='СП 60.13330.2020')], [seg]) == 0
    assert _para_counts(doc) == (0, 0)


def test_fix_docx_valid_after_save(tmp_path):
    doc = Document()
    doc.add_paragraph('Отопление по СНиП 41-01-2003 — раздел.')
    seg = Segment(segment_id='f#p0', file='t.docx', loc=Loc(kind='para', para=0),
                  text='Отопление по СНиП 41-01-2003 — раздел.')
    norms = [NormRef(code='СНиП 41-01-2003', type='SNIP', status='cancelled', mentions=['f#p0'], raw=['СНиП 41-01-2003'])]
    apply_fixes(doc, build_fixes(norms, [seg]), [seg])
    out = tmp_path / 'r.docx'
    doc.save(str(out))
    re = Document(str(out))                    # повторное открытие не падает
    assert 'раздел' in re.paragraphs[0].text   # принятый текст сохранён
    assert 'СНиП' not in re.paragraphs[0].text  # зачёркнутое не в .text


def test_fix_only_cancelled_replaced(tmp_path):
    # active/unchecked/not_found/replaced-без-замены правок не дают
    for st in ('active', 'unchecked', 'not_found'):
        n = NormRef(code='СНиП 41-01-2003', type='SNIP', status=st, mentions=['s'], raw=['СНиП 41-01-2003'])
        assert build_fixes([n], [Segment(segment_id='s', file='t', loc=Loc(), text='СНиП 41-01-2003')]) == []


# ───────────────────────── ZAKUP-83: выгрузка ЕИС (поиск → каталог → проверка) ─────────────────────────
from reviser.eis import download, parse, stats, store


def test_eis_is_tz_rule():
    assert download.is_tz('Техническое задание.docx')
    assert download.is_tz('Описание объекта закупки.pdf')
    assert not download.is_tz('Обоснование НМЦК.docx')              # отсев по NOT_TZ
    assert not download.is_tz('Проект контракта.doc')
    assert not download.is_tz('Протокол подведения итогов.pdf')
    assert not download.is_tz('чертёж.dwg')                        # не документ


def test_eis_unpack_zip_keeps_cyrillic_names(tmp_path):
    arc = tmp_path / 'pkg.zip'
    with zipfile.ZipFile(arc, 'w') as z:
        z.writestr('Техническое задание.docx', 'ТЗ')
    out = download.unpack(arc, tmp_path / 'ex')
    assert [p.name for p in out] == ['Техническое задание.docx']
    assert (tmp_path / 'ex' / 'Техническое задание.docx').read_text(encoding='utf-8') == 'ТЗ'


def test_eis_unpack_rar_without_7zip_fails_clearly(tmp_path, monkeypatch):
    monkeypatch.setattr(download.shutil, 'which', lambda name: None)   # ни 7z, ни unrar, ни bsdtar
    monkeypatch.setattr(download, 'find_7z', lambda: None)             # и не C:\Program Files\7-Zip\7z.exe
    (tmp_path / 'a.rar').write_bytes(b'Rar!\x1a\x07\x00')
    with pytest.raises(RuntimeError, match='7-Zip'):
        download.unpack(tmp_path / 'a.rar', tmp_path / 'o')


def test_eis_parse_search_reads_card():
    page = (
        '<div class="search-registry-entry-block card">'
        '<a href="/epz/order/notice/ea20/view/common-info.html?regNumber=0173100007524000123">x</a>'
        '<div class="registry-entry__header-top__title">44-ФЗ Электронный аукцион</div>'
        '<div class="registry-entry__header-mid__title">Подача заявок</div>'
        '<div class="registry-entry__body-href">Объект закупки</div>'
        '<div class="registry-entry__body-value">Поставка газовых котлов</div>'
        '<div class="price-block__value">1 234 567,89 ₽</div>'
        '</div>')
    out = parse.parse_search(page)
    assert len(out) == 1
    n = out[0]
    assert n.reg_number == '0173100007524000123'
    assert n.object == 'Поставка газовых котлов'
    assert n.method == '44-ФЗ Электронный аукцион' and n.stage == 'Подача заявок'
    assert n.price == 1234567.89


def test_eis_parse_documents_dedup_by_uid():
    page = (
        '<a href="/filestore/public/1.0/download/priz/file.html?uid=ABC123" title="Техническое задание.docx">ф</a>'
        '<a href="https://zakupki.gov.ru/filestore/public/1.0/download/priz/file.html?uid=ABC123">повтор</a>'
        '<a href="/filestore/public/1.0/download/priz/file.html?uid=DEF456">Проект контракта.pdf</a>')
    docs = parse.parse_documents(page)
    assert [d['uid'] for d in docs] == ['ABC123', 'DEF456']        # повтор uid отброшен
    assert docs[0]['name'] == 'Техническое задание.docx'          # имя из title
    assert docs[0]['url'].startswith('https://zakupki.gov.ru')


def test_eis_store_upsert_notice_new_then_update(tmp_path):
    db = store.connect(tmp_path / 'cat')
    n = parse.Notice(reg_number='0173100007524000123', url='https://zakupki.gov.ru/x',
                     object='Котельная', customer='ГБУ «Школа № 1»', price=1234567.89,
                     published='20.11.2026', stage='Подача заявок')
    assert store.upsert_notice(db, n, query='котельная') is True
    assert store.upsert_notice(db, n, query='котельная') is False  # повтор по реестровому номеру
    row = db.execute('select object, customer, price, status from notices where reg_number=?', (n.reg_number,)).fetchone()
    assert row['object'] == 'Котельная' and row['price'] == 1234567.89 and row['status'] == 'found'


def test_eis_import_dir_registers_and_marks_tz(tmp_path):
    src = tmp_path / 'dump'
    pkg = src / '0173100007524000123_котельная'                    # номер из 19 цифр в имени папки
    pkg.mkdir(parents=True)
    (pkg / 'Техническое задание.docx').write_bytes('ТЗ'.encode())
    (pkg / 'Обоснование НМЦК.docx').write_bytes('обоснование'.encode())
    root = tmp_path / 'cat'
    db = store.connect(root)
    assert download.import_dir(db, src, root=root, log=lambda *a: None) == 1
    reg = db.execute("select reg_number from notices where status='imported'").fetchone()['reg_number']
    assert reg == '0173100007524000123'
    tz = [r['name'] for r in db.execute('select name from files where reg_number=? and is_tz=1', (reg,))]
    assert tz == ['Техническое задание.docx']                      # обоснование НМЦК в проверку не идёт


def test_eis_stats_write_empty_catalog(tmp_path):
    root = tmp_path / 'cat'
    s = stats.write(store.connect(root), root)
    assert s['notices']['total'] == 0 and s['checked'] == 0
    assert (root / 'stats.json').exists() and (root / 'stats.md').exists()


# ───────────────────────── ZAKUP-64: дедлайн / откат / офлайн ─────────────────────────
from reviser.extract.llm import extract_requirements


class _Completions:
    def __init__(self, fn):
        self._fn = fn

    def create(self, **kw):
        return self._fn(kw)


class _Chat:
    def __init__(self, fn):
        self.completions = _Completions(fn)


class FakeClient:
    def __init__(self, fn):
        self.chat = _Chat(fn)


def _resp(content):
    msg = type('M', (), {'content': content})()
    return type('R', (), {'usage': None, 'choices': [type('C', (), {'message': msg})()]})()


def _seg(i):
    return Segment(segment_id=f's{i}', file='tz.docx', loc=Loc(kind='para', para=i), text='не менее 0,1 МВт')


def test_llm_partial_batches_mixed():
    # чётные пачки отвечают, нечётные падают -> частичные требования + частичный откат
    def fn(kw):
        if 's1' in kw['messages'][1]['content'] or 's3' in kw['messages'][1]['content']:
            raise RuntimeError('boom')
        sid = 's0' if 's0' in kw['messages'][1]['content'] else 's2'
        req = {'segment_id': sid, 'object': 'о', 'parameter': 'мощность', 'operator': '>=',
               'value': 0.1, 'unit': 'МВт', 'quote': 'не менее 0,1 МВт'}
        return _resp(json.dumps({'requirements': [req]}))
    segs = [_seg(i) for i in range(4)]
    reqs, stats = extract_requirements(segs, client=FakeClient(fn), batch_size=1, concurrency=4)
    assert len(reqs) == 2
    assert set(stats.fallback_ids) == {'s1', 's3'}
    # req_id уникальны среди вернувшихся
    assert len({r.req_id for r in reqs}) == len(reqs)


def test_llm_invalid_json_then_recovers():
    calls = {'n': 0}
    def fn(kw):
        calls['n'] += 1
        if calls['n'] == 1:
            return _resp('это не json')
        req = {'segment_id': 's0', 'object': 'о', 'parameter': 'p', 'operator': '=', 'value': 1, 'unit': 'шт', 'quote': 'q'}
        return _resp(json.dumps({'requirements': [req]}))
    reqs, stats = extract_requirements([_seg(0)], client=FakeClient(fn), batch_size=1)
    assert len(reqs) == 1 and stats.invalid_json == 1 and not stats.fallback_ids


def test_llm_deadline_many_batches():
    def slow(kw):
        time.sleep(2.0)
        return _resp('{"requirements": []}')
    segs = [_seg(i) for i in range(6)]
    t0 = time.perf_counter()
    reqs, stats = extract_requirements(segs, client=FakeClient(slow), batch_size=1, concurrency=6, deadline=0.3)
    assert time.perf_counter() - t0 < 1.5
    assert stats.timed_out and len(stats.fallback_ids) == 6 and reqs == []


def test_norms_status_offline(tmp_path, monkeypatch):
    from reviser.checkers import norms_status
    monkeypatch.setattr(norms_status.config, 'CACHE_DIR', tmp_path)
    monkeypatch.setattr(norms_status, '_reachable', lambda *a, **k: False)
    n = NormRef(code='ГОСТ 12345-2000', type='GOST', status='unchecked')
    t0 = time.perf_counter()
    out = norms_status.check_status([n], online=True)
    assert time.perf_counter() - t0 < 1.0 and out[0].status == 'unchecked'


def test_norms_status_uses_fresh_cache_without_network(tmp_path, monkeypatch):
    from reviser.checkers import norms_status
    monkeypatch.setattr(norms_status.config, 'CACHE_DIR', tmp_path)
    def no_net(*a, **k):
        raise AssertionError('сеть не должна вызываться при свежем кэше')
    monkeypatch.setattr(norms_status, '_reachable', no_net)
    con = norms_status._db()
    con.execute('REPLACE INTO norms VALUES (?,?,?)',
                ('СП 60.13330.2020', json.dumps({'status': 'active'}), time.time()))
    con.commit()
    con.close()
    out = norms_status.check_status([NormRef(code='СП 60.13330.2020', type='SP')], online=True)
    assert out[0].status == 'active'


# ───────────────────────── ZAKUP-20: сверка значений ─────────────────────────
from reviser.checkers.norm_value import check_norm_values


def _nv_seg(text):
    return Segment(segment_id='tz#p0', file='tz.docx', loc=Loc(kind='para', para=0), text=text)


def _nv_req(param, op, val, unit):
    return Requirement(req_id='r0', segment_id='tz#p0', object='объект', parameter=param,
                       operator=op, value=val, unit=unit, quote=f'{param} {val} {unit}')


SP20 = NormRef(code='СП 20.13330.2016', type='SP', mentions=['tz#p0'], raw=['СП 20.13330.2016'])
SP131 = NormRef(code='СП 131.13330.2020', type='SP', mentions=['tz#p0'], raw=['СП 131.13330.2020'])


def test_nv_picks_best_entry_among_same_code():
    seg = _nv_seg('Для посёлка Хета снеговая нагрузка не менее 1,0 кПа (СП 20.13330.2016).')
    r = _nv_req('снеговая нагрузка', '>=', 1.0, 'кПа')
    fs = check_norm_values([r], [SP20], [seg])
    assert len(fs) == 1 and fs[0].severity == 'error' and 'снегов' in fs[0].evidence[1].quote.lower()


def test_nv_dimension_mismatch_skipped():
    # норма в °С, значение ТЗ в кПа -> молча не сверяем (не ложное срабатывание)
    seg = _nv_seg('Для посёлка Хета температура наружного воздуха не менее 1,0 кПа (СП 131.13330.2020).')
    r = _nv_req('температура наружного воздуха пятидневка холодная расчетная', '>=', 1.0, 'кПа')
    fs = check_norm_values([r], [SP131], [seg])
    assert all(f.severity != 'error' for f in fs)   # ошибки из-за разных размерностей быть не должно


def test_nv_wrong_location_cannot_verify():
    seg = _nv_seg('Для города Сочи снеговая нагрузка не менее 1,0 кПа (СП 20.13330.2016).')
    r = _nv_req('снеговая нагрузка', '>=', 1.0, 'кПа')
    fs = check_norm_values([r], [SP20], [seg])
    assert len(fs) == 1 and fs[0].severity == 'review' and 'не удалось сверить' in fs[0].title


def test_nv_no_duplicate_findings():
    seg = _nv_seg('Для посёлка Хета снеговая нагрузка не менее 1,0 кПа (СП 20.13330.2016).')
    r = _nv_req('снеговая нагрузка', '>=', 1.0, 'кПа')
    fs = check_norm_values([r, r], [SP20], [seg])   # одно и то же требование дважды
    assert len(fs) == 1


# ───────────────────────── Сквозной прогон пайплайна (rules, offline) ─────────────────────────
def test_pipeline_end_to_end_offline(tmp_path, monkeypatch):
    from reviser import pipeline
    from reviser.checkers import norms_status
    monkeypatch.setattr(norms_status, '_reachable', lambda *a, **k: False)   # офлайн
    # кэш со статусом отменённого СНиП, чтобы была и правка в Word
    monkeypatch.setattr(norms_status.config, 'CACHE_DIR', tmp_path / 'cache')
    con = norms_status._db()
    con.execute('REPLACE INTO norms VALUES (?,?,?)',
                ('СНиП 41-01-2003', json.dumps({'status': 'cancelled', 'replaced_by': 'СП 60.13330.2020'}), time.time()))
    con.commit()
    con.close()

    src = tmp_path / 'pkg'
    src.mkdir()
    doc = Document()
    doc.add_paragraph('Для посёлка Хета снеговая нагрузка не менее 1,0 кПа (СП 20.13330.2016).')
    doc.add_paragraph('ЛОС производительность 5,0 м3/сут.')
    doc.add_paragraph('ЛОС производительность 11,0 м3/сут.')
    doc.add_paragraph('Отопление по СНиП 41-01-2003.')
    doc.save(str(src / 'tz.docx'))

    job = pipeline.run([src / 'tz.docx'], tmp_path / 'out', use_llm=False, norms_online=True)
    assert job.stage == 'done'
    types = {f.type for f in job.findings}
    assert 'norm_value' in types        # сверка ТЗ vs СП 20.13330
    assert 'norm_status' in types       # отменённый СНиП
    assert 'value_mismatch' in types    # 5,0 vs 11,0 м3/сут
    assert all(f.finding_id for f in job.findings)   # у всех замечаний есть id
    assert job.stats['seconds_total'] < 30

    # result.json валиден, перечитывается в модель
    res = JobResult.model_validate_json((tmp_path / 'out' / 'result.json').read_text(encoding='utf-8'))
    assert res.findings

    # рецензия: исправления внутри docx — замена отменённого НПА (ZAKUP-89) и правка значений (фича 19)
    review = tmp_path / 'out' / 'review' / 'tz.docx'
    rdoc = Document(str(review))
    ins = sum(1 for p in rdoc.paragraphs for _ in p._p.iter(qn('w:ins')))
    dele = sum(1 for p in rdoc.paragraphs for _ in p._p.iter(qn('w:del')))
    assert ins >= 1 and dele >= 1
    deltexts = [t.text for p in rdoc.paragraphs for t in p._p.iter(qn('w:delText'))]
    instexts = [t.text for p in rdoc.paragraphs for el in p._p.iter(qn('w:ins')) for t in el.iter(qn('w:t'))]
    assert any('СНиП 41-01-2003' in (x or '') for x in deltexts)      # отменённый СНиП зачёркнут
    assert any('СП 60.13330.2020' in (x or '') for x in instexts)     # и заменён действующим СП
    with zipfile.ZipFile(review) as z:
        assert 'word/comments.xml' in z.namelist()       # комментарии замечаний на месте


def test_eis_unpack_rar_7z_without_rar_codec_is_not_used(tmp_path, monkeypatch):
    """p7zip без кодека RAR (Fedora) сканирует .rar, находит внутри ZIP-сигнатуру .docx и выдаёт его внутренности
    (_rels/.rels, word/document.xml) за файлы закупки. Такой 7z для .rar не берём; тип архива 7z задаём явно."""
    monkeypatch.setattr(download.shutil, 'which', lambda name: '/usr/bin/7z' if name == '7z' else None)
    monkeypatch.setattr(download, '_7z_formats', lambda exe: frozenset({'zip', '7z'}))
    assert not download.can_unpack('.rar')
    (tmp_path / 'a.rar').write_bytes(b'Rar!\x1a\x07\x00')
    with pytest.raises(RuntimeError, match='7-Zip с поддержкой RAR'):
        download.unpack(tmp_path / 'a.rar', tmp_path / 'o')
    assert download._unpack_cmds(tmp_path / 'a.7z', tmp_path / 'o')[0][:4] == ['/usr/bin/7z', 'e', '-y', '-t7z']


def test_eis_unpack_falls_back_to_next_tool(tmp_path, monkeypatch):
    """Первый распаковщик отказал — его недораспакованное убрано, работает следующий."""
    calls = []

    def fake_run(cmd, dest, max_bytes):
        calls.append(cmd[0])
        (dest / 'мусор.xml').write_text('x')
        if cmd[0] == '7z':
            raise download.subprocess.CalledProcessError(2, cmd)
        (dest / 'ТЗ.docx').write_text('ТЗ')

    monkeypatch.setattr(download, '_unpack_cmds', lambda a, d: [['7z'], ['unrar']])
    monkeypatch.setattr(download, '_run_unpacker', fake_run)
    (tmp_path / 'o').mkdir()
    out = download.unpack(tmp_path / 'a.rar', tmp_path / 'o')
    assert calls == ['7z', 'unrar'] and sorted(p.name for p in out) == ['ТЗ.docx', 'мусор.xml']


def test_find_7z_windows_program_files(tmp_path, monkeypatch):
    """ZAKUP-120: установщик 7-Zip на Windows не добавляет себя в PATH — ищем в Program Files."""
    exe = tmp_path / '7z.exe'
    exe.write_bytes(b'')
    monkeypatch.setattr(download.shutil, 'which', lambda name: None)
    monkeypatch.setattr(download, '_7Z_WINDOWS', (str(tmp_path / 'нет' / '7z.exe'), str(exe)))
    monkeypatch.setattr(download.os, 'name', 'nt')
    assert download.find_7z() == str(exe)
    monkeypatch.setattr(download.os, 'name', 'posix')
    assert download.find_7z() is None
    monkeypatch.setattr(download.shutil, 'which', lambda name: '/usr/bin/7zz' if name == '7zz' else None)
    assert download.find_7z() == '/usr/bin/7zz'       # пакет 7zip в Debian bookworm (образ Docker)
