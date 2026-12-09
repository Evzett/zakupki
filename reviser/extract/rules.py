"""Офлайн-экстрактор на правилах: запасной путь без LLM и нижняя планка для бенчмарка моделей.

Ловит «не менее / не более / в течение / от … до / = » + число + единица, «N (слово) <объект> … по X».
object/parameter берёт из раздела (левая ячейка таблицы) и слов перед числом — грубо, но детерминированно.
"""
from __future__ import annotations

import re

from ..contracts import Requirement, Segment
from .prefilter import NORM_CODE, NUM, UNIT

OPS = [(r'не\s+менее|не\s+ниже|минимум|от\s+(?=\d)', '>='), (r'не\s+более|не\s+выше|в\s+течение(?:\s+не\s+более)?|не\s+позднее|до\s+(?=\d)', '<=')]
REQ = re.compile(rf'(?P<op>(?:не\s+менее|не\s+ниже|не\s+более|не\s+выше|в\s+течение(?:\s+не\s+более)?)\s*)?'
                 rf'(?P<num>{NUM})\s*(?:\([^)]{{1,30}}\)\s*)?(?P<unit>{UNIT})', re.I)
MULT = re.compile(r'(\d+)\s*(?:\([а-я]+\)\s*)?(котл\w*|насос\w*|модул\w*|блок\w*|установ\w*|резервуар\w*)', re.I)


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
            before = re.findall(r'[А-Яа-яЁё]+', text[max(0, m.start() - 60):m.start()])
            param = ' '.join(before[-3:]) if before else s.section[:40]
            total = bool(re.search(r'суммарн|общ(ая|ей)', text[max(0, m.start() - 80):m.start()], re.I))
            k = int(mult.group(1)) if mult and not total and mult.start() < m.start() else 1
            out.append(Requirement(segment_id=s.segment_id, object=s.section[:60] or param, parameter=param,
                                   operator=op, value=float(m.group('num').replace(',', '.')),
                                   unit=m.group('unit'), multiplier=k, aggregate='total' if total else 'each',
                                   quote=s.text[max(0, m.start() - 40):m.end() + 5].strip()))
    for i, r in enumerate(out):
        r.req_id = f'r{i}'
    return out
