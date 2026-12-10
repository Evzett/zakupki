"""Полное покрытие распознавания и сверки решений ФАС (reviser/fas.py)."""
import json
from types import SimpleNamespace

from reviser import fas
from reviser.contracts import Evidence, Finding, Loc, Segment
from reviser.fas import split_decisions


def _s(file, i, text):
    return Segment(segment_id=f'{file}#p{i}', file=file, loc=Loc(), text=text)


def seg(sid, text, file='ТЗ.docx'):
    return Segment(segment_id=sid, file=file, loc=Loc(), text=text)


def test_split_decisions_and_papers():
    segs = [
        seg('r#1', 'Федеральная антимонопольная служба. РЕШЕНИЕ по делу № 1044', 'решение.pdf'),
        seg('p#1', 'Федеральная антимонопольная служба. ПРЕДПИСАНИЕ № 1044', 'предписание.pdf'),
        seg('j#1', 'ЖАЛОБА по 44-ФЗ о нарушении контрактной системы', 'жалоба.docx'),
        seg('t#1', 'Техническое задание на поставку котельной.', 'ТЗ.docx'),
    ]
    rest, decs = fas.split_decisions(segs)
    assert list(decs) == ['решение.pdf']
    assert fas.split_decisions.papers == {'предписание.pdf', 'жалоба.docx'}
    assert [s.file for s in rest] == ['ТЗ.docx']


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
    segs = [
        seg('t#0', 'Решение о закупке принято заказчиком.', 'ТЗ.docx'),
        seg('t#1', 'Соответствие требованиям антимонопольного законодательства.', 'ТЗ.docx'),
    ]
    rest, decisions = fas.split_decisions(segs)
    assert not decisions and len(rest) == 2


def test_complaint_is_not_decision():
    """Жалоба адресована в ФАС и просит рассмотреть — но это доводы участника, а не признанные нарушения."""
    segs = [_s('жалоба.docx', 0, 'Федеральная антимонопольная служба'),
            _s('жалоба.docx', 1, 'ЖАЛОБА на положения извещения'),
            _s('жалоба.docx', 2, 'По результатам рассмотрения жалобы прошу признать её обоснованной.')]
    rest, decisions = split_decisions(segs)
    assert not decisions and not rest           # бумага ФАС: не решение и не ТЗ


def test_ufas_decision_without_full_name():
    segs = [_s('решение.odt', 0, 'РЕШЕНИЕ'),
            _s('решение.odt', 1, 'Комиссии по контролю в сфере закупок по делу № 012/06/105-799/2026'),
            _s('решение.odt', 2, 'Комиссия Марийского УФАС России по контролю в сфере закупок, рассмотрев жалобу')]
    _, decisions = split_decisions(segs)
    assert list(decisions) == ['решение.odt']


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


def test_locate_quote_checks_length_and_normalization():
    s = seg('t#1', 'Требуется поставка товара с «жёсткими» условиями оплаты.')
    assert fas._locate('коротко', [s]) is None
    assert fas._locate('поставка товара с жесткими условиями', [s]) is None
    assert fas._locate('поставка товара с «жесткими» условиями', [s]) == s
    assert fas._locate('совершенно другой текст которого нет', [s]) is None


def test_match_decisions_found_added_and_error(monkeypatch):
    assert fas.match_decisions({}, [], []) == []

    tz_segs = [
        seg('t#1', 'Гарантийный срок составляет 24 месяца с даты акта ПНР.'),
        seg('t#2', 'Участник обязан предоставить образцы товара до окончания подачи заявок.'),
    ]
    existing = [
        Finding(finding_id='F1', type='value_mismatch', severity='error',
                title='Гарантийный срок: 24 месяца vs 5 лет',
                evidence=[Evidence(segment_id='t#1', file='ТЗ.docx', quote='24 месяца')],
                calculation='24 мес vs 60 мес')
    ]
    payload = {
        'violations': [
            {
                'summary': 'Противоречие в гарантийном сроке 24 месяца и 5 лет',
                'tz_quote': 'Гарантийный срок составляет 24 месяца',
                'keywords': ['гарантийный', 'срок', 'месяца'],
            },
            {
                'summary': 'Незаконное требование предоставить образцы товара до подачи заявок',
                'tz_quote': 'Участник обязан предоставить образцы товара до окончания подачи заявок',
                'keywords': ['образцы', 'заявок'],
            },
        ]
    }

    class FakeCompletions:
        def create(self, **kwargs):
            content = kwargs['messages'][1]['content']
            if 'СЛОМАННОЕ' in content:
                raise RuntimeError('llm failed')
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload, ensure_ascii=False)))],
                usage=SimpleNamespace(cost=0.12),
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    monkeypatch.setattr('reviser.extract.llm.make_client', lambda: fake_client)

    stats = {}
    extra = fas.match_decisions(
        {'решение.pdf': [seg('r#1', 'РЕШЕНИЕ ФАС')], 'битое.pdf': [seg('b#1', 'СЛОМАННОЕ')]},
        existing, tz_segs, stats=stats
    )
    assert len(extra) == 1
    assert 'Признано нарушением в решении ФАС' in extra[0].title
    assert stats['fas']['violations'] == 2 and stats['fas']['found_by_reviser'] == 1
    assert any(it.get('error') for it in stats['fas']['items'])
    assert stats['fas']['cost_rub'] == 0.24          # извлечение нарушений + сопоставление (ответ не по формату → по словам)
