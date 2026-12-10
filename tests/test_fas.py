"""Решение ФАС в пакете: распознаётся по тексту и отделяется от документов заказчика (ZAKUP-123)."""
from reviser.contracts import Loc, Segment
from reviser.fas import split_decisions


def _s(file, i, text):
    return Segment(segment_id=f'{file}#p{i}', file=file, loc=Loc(), text=text)


def test_fas_decision_split():
    segs = [_s('ТЗ.docx', 0, 'Гарантийный срок 24 месяца.'),
            _s('решение.pdf', 0, 'Управление Федеральной антимонопольной службы по Красноярскому краю'),
            _s('решение.pdf', 1, 'РЕШЕНИЕ по делу № 024/06/33-1234/2026'),
            _s('решение.pdf', 2, 'Комиссия, рассмотрев жалобу, признала её обоснованной.')]
    rest, decisions = split_decisions(segs)
    assert [s.file for s in rest] == ['ТЗ.docx']
    assert list(decisions) == ['решение.pdf']


def test_fas_decision_split_ufas_abbrev():
    """В шапках региональных решений часто пишут сокращение «УФАС» без «антимонопольной службы»."""
    segs = [_s('Приложение3.docx', 0, 'Ширина > 450 и <= 500 мм.'),
            _s('решение_марийское.docx', 0, 'РЕШЕНИЕ'),
            _s('решение_марийское.docx', 1, 'Комиссии по контролю в сфере закупок по делу № 012/06/105-799/2026'),
            _s('решение_марийское.docx', 2, 'Комиссия Марийского УФАС России рассмотрела жалобу ООО на положения извещения.')]
    rest, decisions = split_decisions(segs)
    assert [s.file for s in rest] == ['Приложение3.docx']
    assert list(decisions) == ['решение_марийское.docx']


def test_plain_tz_is_not_decision():
    segs = [_s('ТЗ.docx', 0, 'Решение о закупке принято заказчиком.'),
            _s('ТЗ.docx', 1, 'Соответствие требованиям антимонопольного законодательства.')]
    rest, decisions = split_decisions(segs)
    assert not decisions and len(rest) == 2


def test_match_decisions_counts_and_ids(monkeypatch):
    """«Найдено X из Y»: совпавшее нарушение ссылается на замечание ревизора, ненайденное с цитатой из пакета
    добавляется замечанием, и его номер совпадает с тем, что даст общая перенумерация в pipeline."""
    from reviser import fas
    from reviser.contracts import Evidence, Finding

    tz = [_s('ТЗ.docx', 0, 'Котлы: 3 шт. по 0,1 МВт, суммарная мощность не менее 0,4 МВт.'),
          _s('ТЗ.docx', 1, 'Гарантийный срок на оборудование — 6 месяцев с даты поставки.')]
    found = Finding(finding_id='F1', type='arithmetic', severity='error', title='Мощность котлов не сходится',
                    evidence=[Evidence(segment_id='ТЗ.docx#p0', file='ТЗ.docx', quote=tz[0].text)],
                    calculation='3 × 0,1 = 0,3 < 0,4 МВт суммарная мощность котлов')
    monkeypatch.setattr(fas, 'extract_violations', lambda segs, model=None, usage=None: [
        {'summary': 'Суммарная мощность котлов не соответствует количеству котлов', 'tz_quote': '',
         'keywords': ['мощность', 'котлов', 'суммарная']},
        {'summary': 'Гарантийный срок занижен', 'tz_quote': 'Гарантийный срок на оборудование — 6 месяцев',
         'keywords': ['гарантийный']},
        {'summary': 'Нет требований к упаковке', 'tz_quote': '', 'keywords': ['упаковка']}])
    stats: dict = {}
    extra = fas.match_decisions({'решение.pdf': []}, [found], tz, stats=stats)
    assert [f.finding_id for f in extra] == ['F2'] and extra[0].evidence[0].segment_id == 'ТЗ.docx#p1'
    assert stats['fas']['violations'] == 3 and stats['fas']['found_by_reviser'] == 1
    assert [(i['found_by'], i.get('added')) for i in stats['fas']['items']] == [('F1', None), (None, 'F2'), (None, None)]


def test_fas_summary_and_file_role():
    """Карточка пакета и левая колонка: бейдж «Решение ФАС · эталон», «найдено X из Y», ссылки на замечания."""
    from reviser import views
    from reviser.contracts import Evidence, FileStatus, Finding, JobResult

    ev = [Evidence(segment_id='ТЗ.docx#p0', file='ТЗ.docx', quote='…')]
    res = JobResult(job_id='j', files=[FileStatus(name='ТЗ.docx', status='parsed', segments=3),
                                       FileStatus(name='решение.pdf', status='parsed', segments=40),
                                       FileStatus(name='жалоба.pdf', status='parsed', segments=12)],
                    findings=[Finding(finding_id=f'F{i}', type='text_conflict', severity='error', title='x', evidence=ev)
                              for i in (1, 2)],
                    stats={'fas': {'files': ['решение.pdf'], 'papers': ['жалоба.pdf'], 'violations': 3, 'found_by_reviser': 1,
                                   'items': [{'file': 'решение.pdf', 'summary': 'а', 'found_by': 'F1'},
                                             {'file': 'решение.pdf', 'summary': 'б', 'found_by': None, 'added': 'F2'},
                                             {'file': 'решение.pdf', 'summary': 'в', 'found_by': None}]}})
    ld = views.Loaded(None, res, [], {}, [], {})
    assert {f['name']: f['role'] for f in views.files(ld, {})} == {'ТЗ.docx': None, 'решение.pdf': 'fas_decision',
                                                                'жалоба.pdf': 'fas_paper'}
    s = views.fas_summary(ld)
    assert (s['violations'], s['found'], s['added']) == (3, 1, 1)
    assert [(i['found_by'], i['added_id']) for i in s['items']] == [('F1', None), (None, 'F2'), (None, None)]

    res.stats = {'fas': {'files': ['решение.pdf']}}       # проверка без модели: решение распознано, не сверялось
    assert views.fas_summary(ld)['violations'] is None
    res.stats = {'fas': {'files': [], 'papers': ['жалоба.pdf']}}   # только жалоба: бейдж есть, сверки нет
    assert views.fas_summary(ld) is None
    res.stats = {}
    assert views.fas_summary(ld) is None


def test_package_title_not_from_fas_file(tmp_path):
    """Пакет «ТЗ + решение ФАС» называется по ТЗ, а не по решению (сортировка по алфавиту ставила «Решение» первым)."""
    from reviser.packages import _title_from
    names = ['Решение ФАС 024-06-33-1234.docx', 'Жалоба ООО Тепло.pdf', 'ТЗ котельная.docx']
    assert _title_from([tmp_path / n for n in names]) == 'ТЗ котельная'
    assert _title_from([tmp_path / 'Решение ФАС.pdf']) == 'Решение ФАС'      # другого нет — берём что есть
