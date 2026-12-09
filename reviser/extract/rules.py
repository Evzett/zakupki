"""Офлайн-экстрактор на правилах: запасной путь без LLM и нижняя планка для бенчмарка моделей.

Ловит «не менее / не более / в течение / от … до / = » + число + единица, «N (слово) [прилаг.] <объект> … X».
Параметр — именная группа вокруг «головы» в той же фразе («суммарная тепловая мощность», «производительность»,
«высота помещений»); для сроков — что делается в срок («срок ремонта или замены», «гарантийный срок»).
Объект — оборудование из фразы (котёл, котельная, очистные сооружения…), иначе раздел (левая ячейка таблицы).
Грубо, но детерминированно.
"""
from __future__ import annotations

import re

from ..contracts import Requirement, Segment
from .prefilter import NORM_CODE, NUM, UNIT

OPS = [(r'не\s+менее|не\s+ниже|минимум|от\s+(?=\d)', '>='), (r'не\s+более|не\s+выше|в\s+течение(?:\s+не\s+более)?|не\s+позднее|до\s+(?=\d)', '<=')]
REQ = re.compile(rf'(?P<op>(?:не\s+менее|не\s+ниже|не\s+более|не\s+выше|в\s+течение(?:\s+не\s+более)?)\s*)?'
                 rf'(?P<num>{NUM})\s*(?:\([^)]{{1,30}}\)\s*)?(?P<unit>{UNIT})', re.I)
EQUIPMENT = r'котл\w*|котел|котёл|насос\w*|модул\w*|блок\w*|установ\w*|резервуар\w*'
# «3 (три) водогрейных котла»: до двух прилагательных между числом и объектом
MULT = re.compile(rf'(\d+)\s*(?:\([а-яё]+\)\s*)?(?:[а-яё]+(?:ых|их|ые|ие)\s+){{0,2}}({EQUIPMENT})', re.I)
# Оборудование и сооружения, к которым относится требование. Помещения и здание сюда не входят:
# «высота помещений» — это параметр, а не объект.
OBJECT = re.compile(r'(?:локальн\w+\s+)?очистн\w+\s+сооружени\w+|\bЛОС\b|\bКНС\b|\bБМК\b|котельн\w+|котл\w*|котел\b|котёл\b|'
                    r'насос\w*|резервуар\w*|трубопровод\w*|вентилятор\w*|трансформатор\w*|генератор\w*', re.I)
# «Головы» параметров: с них начинается именная группа
HEAD = re.compile(r'\b(?:мощност|производительност|высот|толщин|температур|давлени|срок|гаранти|расход|объ[её]м|площад|'
                  r'длин|ширин|глубин|диаметр|напряжени|нагрузк|масс|напор|скорост|уклон|сопротивлени|уров|[её]мкост|'
                  r'влажност|освещ[её]нност|расстояни|количеств|запас)\w*|\bвес(?:а|ом|у)?\b', re.I)
ADJ = re.compile(r'[а-яё]+(?:ая|яя|ой|ей|ый|ий|ое|ее|ые|ие|ых|их|ую|юю|ого|его|ому|ему|ыми|ими)$', re.I)
# На этих словах именная группа заканчивается: глаголы-связки и служебные слова перед числом
STOP_WORDS = re.compile(r'^(?:долж\w*|необходим\w*|быть|будет|составля\w*|состав\w*|предусм\w*|обеспеч\w*|принима\w*|обязан\w*|'
                        r'обязу\w*|устанавлива\w*|не|менее|более|ниже|выше|от|до|каждый|каждого|каждая|в|течение|'
                        r'согласно|по|равн\w*|котор\w*|при|с|и|или|—|–|-)$', re.I)
VERB = re.compile(r'[а-яё]+(?:ется|ются|ться|тся|ать|ять|ить|еть|ыть|ует|ают|яет|ит|ят)$', re.I)
# Что делается в срок: для сроков это и есть параметр
ACTIONS = [(r'ремонт\w*', 'ремонта'), (r'замен\w*', 'замены'), (r'восстановлени\w*', 'восстановления работоспособности'),
           (r'устранени\w*', 'устранения недостатков'), (r'поставк\w*', 'поставки'), (r'монтаж\w*', 'монтажа'),
           (r'выполнени\w*', 'выполнения работ'), (r'рассмотрени\w*', 'рассмотрения'), (r'оплат\w*', 'оплаты')]
GUARANTEE = re.compile(r'гаранти\w*\s+срок\w*|гаранти[яиюей]\b|гарантийн\w+\s+обязательств\w*', re.I)
CLAUSE_END = re.compile(r'[.;!?](?=\s+\S)')
# «на высоте 1800 мм» — место установки, а не высота самого объекта
PLACEMENT = {'высот': 'высота установки', 'глубин': 'глубина заложения', 'расстояни': 'расстояние'}
PREP_TAIL = re.compile(r'(?:\s+(?:в|на|из|от|до|для|по|с|к|у|при|над|под|за|и|или|[—–-]))+$', re.I)
FEM_A = ('высот', 'толщин', 'температур', 'длин', 'ширин', 'глубин', 'нагрузк', 'масс')


def _nominative(word: str) -> str:
    """«производительностью» -> «производительность», «высоте» -> «высота» (только для «головы» без прилагательных)."""
    w = word.lower()
    m = re.match(r'(.+ост)(?:ь|и|ью)$', w)
    if m:
        return m.group(1) + 'ь'
    for st in FEM_A:
        if w.startswith(st) and len(w) - len(st) <= 2:
            return st + 'а'
    return w


def _clause(text: str, pos: int) -> tuple[int, str]:
    """Начало и текст фразы, в которой стоит число (от конца предыдущего предложения до числа)."""
    start = 0
    for m in CLAUSE_END.finditer(text, 0, pos):
        start = m.end()
    return start, text[start:pos]


def _object(clause: str, before: str, mult: re.Match | None, section: str) -> str:
    if mult:
        return mult.group(2).lower()
    for src in (clause, before):
        found = list(OBJECT.finditer(src))
        if found:
            return found[-1].group(0).lower()
    return section[:60]


def _duration_param(clause: str) -> str | None:
    """«в течение 20 дней» после «ремонт или замену» -> «срок ремонта или замены»; после «гарантийного срока» -> «гарантийный срок»."""
    hits = []
    for rx, gen in ACTIONS:
        hits += [(m.start(), gen) for m in re.finditer(rx, clause, re.I)]
    g = [m.start() for m in GUARANTEE.finditer(clause)]
    if g and (not hits or max(g) > max(p for p, _ in hits)):
        return 'гарантийный срок'
    if not hits:
        return None
    names = []
    for _, gen in sorted(hits):
        if gen not in names:
            names.append(gen)
    return 'срок ' + ' или '.join(names[-2:])


def _noun_param(clause: str) -> str | None:
    """Первая «голова» во фразе + до трёх прилагательных перед ней + хвост до глагола или служебного слова (≤ 5 слов).
    Объект из хвоста убираем: «производительность локальных очистных сооружений» -> «производительность»."""
    h = HEAD.search(clause)
    if not h:
        return None
    if re.search(r'\bна\s+$', clause[:h.start()], re.I):
        for st, name in PLACEMENT.items():
            if h.group(0).lower().startswith(st):
                return name
    words_before = re.findall(r'[А-Яа-яЁё]+', clause[:h.start()])
    adj = []
    for w in reversed(words_before):
        if not ADJ.match(w) or len(adj) == 3:
            break
        adj.insert(0, w)
    tail_text = OBJECT.sub(' ', clause[h.end():])
    tail = []
    for w in re.findall(r'[А-Яа-яЁё]+|[—–-]', tail_text):
        if STOP_WORDS.match(w) or VERB.match(w) or len(tail) == 5:
            break
        tail.append(w)
    head = h.group(0) if adj else _nominative(h.group(0))
    return PREP_TAIL.sub('', ' '.join([*adj, head, *tail])).lower()


def extract_rules(segments: list[Segment]) -> list[Requirement]:
    out = []
    for s in segments:
        text = NORM_CODE.sub(lambda m: ' ' * len(m.group(0)), s.text)
        mult = MULT.search(text)
        for m in REQ.finditer(text):
            op_txt = (m.group('op') or '').lower()
            op = '='
            for rx, o in OPS:
                if re.match(rx, op_txt):
                    op = o
            _, clause = _clause(text, m.start())
            unit = m.group('unit')
            is_duration = bool(re.match(r'календарн|рабоч|дн|сут(?!.*/)|час|мес|лет|год', unit, re.I))
            param = (_duration_param(clause) if is_duration else None) or _noun_param(clause)
            if not param:
                before = re.findall(r'[А-Яа-яЁё]+', text[max(0, m.start() - 60):m.start()])
                param = ' '.join(before[-3:]) if before else s.section[:40]
            total = bool(re.search(r'суммарн|общ(ая|ей)', text[max(0, m.start() - 80):m.start()], re.I))
            mult_here = mult if mult and not total and mult.start() < m.start() else None
            out.append(Requirement(segment_id=s.segment_id, object=_object(clause, text[:m.start()], mult_here, s.section),
                                   parameter=param, operator=op, value=float(m.group('num').replace(',', '.')),
                                   unit=unit, multiplier=int(mult_here.group(1)) if mult_here else 1,
                                   aggregate='total' if total else 'each',
                                   quote=s.text[max(0, m.start() - 40):m.end() + 5].strip()))
    for i, r in enumerate(out):
        r.req_id = f'r{i}'
    return out
