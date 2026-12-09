"""Битые перекрёстные ссылки внутри пакета (фича 13, CHK-10).

1. Оглавление пакета: какие приложения есть (по имени файла и заголовку в начале файла) и какие номера
   пунктов есть в каждом файле (номер в начале абзаца или в первом столбце таблицы, плюс автонумерация
   Word, которой нет в тексте абзаца — её считаем по numbering.xml).
2. Ссылки «Приложение № N», «см. п. X.Y», «согласно разделу N»: цель должна существовать.
3. Карточка: цитата ссылки + «такого приложения/пункта в пакете нет» + что есть.

Ссылки на приложения к контракту, постановлению, ГОСТ и т. п. и на пункты статей закона, СП, ГОСТ
не проверяем: их целей в пакете и не должно быть. Битое приложение — warning; битый пункт — review
(автонумерацию Word восстанавливаем приближённо).
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from ..contracts import Evidence, FileStatus, Finding, Segment

MAX_EVIDENCE = 5
MIN_POINTS = 3          # меньше номеров в файле — нумерацию не видим, пункты не проверяем
HEAD_SEGMENTS = 6       # заголовок «Приложение № N к ТЗ» ищем в первых абзацах файла

NUM = r'\d{1,2}(?:\.\d{1,2})?'
# к чему приложение: пусто или к ТЗ / описанию объекта закупки; «к контракту», «к постановлению» — не наше
OWN_DOC = r'(?:ТЗ|тех\w*\s+задани\w*|описани\w*\s+объекта|настоящ\w*)'
FOREIGN = re.compile(r'^\s*к\s+(?!' + OWN_DOC + r')[А-ЯЁа-яё«"]', re.I)

ATT_IN_NAME = re.compile(r'(?:^|[^а-яё])прил(?:ожение|\.)?[\s_№.-]*(\d{1,2}(?:[._]\d{1,2})?)(?!\d)', re.I)
ATT_HEADING = re.compile(r'^\s*Приложение\s*(?:№\s*)?(' + NUM + r')(?!\d)', re.I)
ATT_REF = re.compile(
    r'(?<![А-ЯЁа-яё])прил(?:ожени[еяюий]\w*|\.)\s*(?:№№?\s*)?'
    r'(' + NUM + r'(?:\s*(?:,|и|или|-|–|—)\s*(?:№\s*)?' + NUM + r')*)(?![\d.,]\d)', re.I)

POINT_REF = re.compile(
    r'(?<![А-ЯЁа-яё])(?P<kind>п\.\s*п\.|пп\.|п\.|подпункт\w*|пункт\w*|раздел\w*)\s*(?:№\s*)?'
    r'(?P<nums>\d{1,2}(?:\.\d{1,2}){0,3}(?:\s*(?:,|и|или|-|–|—)\s*\d{1,2}(?:\.\d{1,2}){0,3})*)(?![\d,]\d)', re.I)
# пункт чужого документа: «п. 2 ч. 1 ст. 33», «п. 5.3 СП 60.13330», «п. 4 контракта»
FOREIGN_AFTER = re.compile(
    r'^\.?\s*(?:,\s*)?(?:ч\.|част|ст\.|стат|табл|ГОСТ|СП\b|СНиП|СанПиН|ПУЭ|МДС|ФЗ|№\s*\d+-ФЗ|федерал|закон|'
    r'кодекс|постановлени|приказ|правил|регламент|положени|контракт|договор|извещени|документаци|заявк|'
    r'норм|стандарт|указани|инструкци|методик|решени|письм)', re.I)
FOREIGN_BEFORE = re.compile(r'(?:ГОСТ|СП|СНиП|СанПиН|ПУЭ|ФЗ|ст\.|статьи|статье|Правил\w*|кодекса)[^.;:]{0,25}$', re.I)
IN_ATT = re.compile(r'^[\s,]*(?:настоящего\s+)?Приложени[яюи]\s*(?:№\s*)?(' + NUM + r')(?!\d)', re.I)
IN_TZ = re.compile(r'^[\s,]*(?:Техническ\w+\s+задани\w+|ТЗ\b|Описани\w+\s+объекта)', re.I)

POINT_TEXT = re.compile(r'^\s*(?:Раздел\s+)?(\d{1,2}(?:\.\d{1,2}){0,3})(?:\.|\))?(?:\s+(?=[^\d\s])|\s*$)')


def _norm_num(s: str) -> str:
    return s.replace('_', '.').strip('.')


def _split(nums: str) -> list[str]:
    """«1, 2 и 4» -> [1, 2, 4]; «5.1–5.3» -> [5.1, 5.3] (концы диапазона); «1–3» -> [1, 2, 3]."""
    parts = re.split(r'\s*(,|и|или|-|–|—)\s*', nums.replace('№', ''))
    out: list[str] = []
    i = 0
    while i < len(parts):
        tok = parts[i].strip()
        if tok in {'-', '–', '—'} and out and i + 1 < len(parts):
            a, b = out[-1], parts[i + 1].strip()
            if a.isdigit() and b.isdigit() and 0 < int(b) - int(a) < 20:
                out.extend(str(k) for k in range(int(a) + 1, int(b) + 1))
            else:
                out.append(b)
            i += 2
            continue
        if re.fullmatch(r'\d{1,2}(?:\.\d{1,2})*', tok):
            out.append(tok)
        i += 1
    return out


# ---------- оглавление пакета ----------

def _attachments(files: list[str], segments: list[Segment]) -> dict[str, set[str]]:
    """номер приложения -> файлы."""
    att: dict[str, set[str]] = defaultdict(set)
    for name in files:
        m = ATT_IN_NAME.search(Path(name).stem)
        if m:
            att[_norm_num(m.group(1))].add(name)
    by_file: dict[str, list[Segment]] = defaultdict(list)
    for s in segments:
        by_file[s.file].append(s)
    for name, segs in by_file.items():
        for s in segs[:HEAD_SEGMENTS]:
            m = ATT_HEADING.match(s.text)
            if m and len(s.text) < 200 and not FOREIGN.match(s.text[m.end():]):
                att[m.group(1)].add(name)
                break
    return att


def _decimal_numbering(path: Path) -> set[str]:
    """Номера автонумерации Word («5.3.» из lvlText %1.%2.), которых нет в тексте абзацев."""
    from docx import Document
    from docx.oxml.ns import qn

    doc = Document(str(path))
    try:
        numbering = doc.part.numbering_part.element
    except (KeyError, NotImplementedError, AttributeError):
        return set()
    W = lambda tag: qn(f'w:{tag}')  # noqa: E731
    val = lambda el: el.get(W('val')) if el is not None else None  # noqa: E731

    abstract: dict[str, dict[int, tuple[str, str, int]]] = {}
    for an in numbering.findall(W('abstractNum')):
        lv = {}
        for lvl in an.findall(W('lvl')):
            lv[int(lvl.get(W('ilvl')))] = (val(lvl.find(W('numFmt'))) or 'decimal', val(lvl.find(W('lvlText'))) or '',
                                           int(val(lvl.find(W('start'))) or 1))
        abstract[an.get(W('abstractNumId'))] = lv
    nums: dict[str, tuple[str, dict[int, int]]] = {}
    for n in numbering.findall(W('num')):
        overrides = {int(o.get(W('ilvl'))): int(val(o.find(W('startOverride'))))
                     for o in n.findall(W('lvlOverride')) if o.find(W('startOverride')) is not None}
        nums[n.get(W('numId'))] = (val(n.find(W('abstractNumId'))), overrides)

    style_num: dict[str, tuple[str, int]] = {}
    for st in doc.styles.element.findall(W('style')):
        npr = st.find(f"{W('pPr')}/{W('numPr')}")
        if npr is not None and val(npr.find(W('numId'))):
            style_num[st.get(W('styleId'))] = (val(npr.find(W('numId'))), int(val(npr.find(W('ilvl'))) or 0))

    counters: dict[str, dict[int, int]] = defaultdict(dict)
    started: set[str] = set()
    labels: set[str] = set()
    for p in doc.element.body.iter(W('p')):
        ppr = p.find(W('pPr'))
        npr = ppr.find(W('numPr')) if ppr is not None else None
        if npr is not None and val(npr.find(W('numId'))):
            num_id, ilvl = val(npr.find(W('numId'))), int(val(npr.find(W('ilvl'))) or 0)
        else:
            sid = val(ppr.find(W('pStyle'))) if ppr is not None else None
            if sid not in style_num:
                continue
            num_id, ilvl = style_num[sid]
        if num_id == '0' or num_id not in nums:
            continue
        aid, overrides = nums[num_id]
        levels = abstract.get(aid, {})
        if ilvl not in levels:
            continue
        cnt = counters[aid]
        if num_id not in started:
            started.add(num_id)
            for k, v in overrides.items():
                cnt[k] = v - 1
        cnt[ilvl] = cnt.get(ilvl, levels[ilvl][2] - 1) + 1
        for deeper in [k for k in cnt if k > ilvl]:
            del cnt[deeper]
        fmt, text, _ = levels[ilvl]
        used = [int(x) - 1 for x in re.findall(r'%(\d)', text)]
        if not used or any(levels.get(k, ('',))[0] not in ('decimal', 'decimalZero') for k in used):
            continue
        label = re.sub(r'%(\d)', lambda m: str(cnt.get(int(m.group(1)) - 1, levels.get(int(m.group(1)) - 1, ('', '', 1))[2])), text)
        m = re.match(r'^\s*(\d{1,2}(?:\.\d{1,2}){0,3})', label)
        if m:
            labels.add(m.group(1))
    return labels


def _points(segments: list[Segment], docx: dict[str, Path]) -> dict[str, set[str]]:
    """файл -> номера пунктов и разделов."""
    pts: dict[str, set[str]] = defaultdict(set)
    for s in segments:
        if s.loc.kind == 'table' and s.loc.col not in (0, None):
            continue
        m = POINT_TEXT.match(s.text)
        if m:
            pts[s.file].add(m.group(1))
    for name, path in docx.items():
        try:
            pts[name] |= _decimal_numbering(Path(path))
        except Exception:  # noqa: BLE001 — нумерация не прочиталась: остаёмся с номерами из текста
            pass
    return pts


def _exists(num: str, have: set[str]) -> bool:
    """Пункт есть, если есть он сам или его подпункты (раздел «5» есть, когда есть «5.1»)."""
    return num in have or any(h.startswith(num + '.') for h in have)


def _ranges(nums: list[str]) -> str:
    """[1, 2, 3, 5] -> «1–3, 5»."""
    ints = sorted({int(n) for n in nums if n.isdigit()})
    out, i = [], 0
    while i < len(ints):
        j = i
        while j + 1 < len(ints) and ints[j + 1] == ints[j] + 1:
            j += 1
        out.append(str(ints[i]) if i == j else f'{ints[i]}–{ints[j]}')
        i = j + 1
    return ', '.join(out)


def _sort_key(n: str):
    return [int(x) for x in n.split('.')]


def _quote(text: str, a: int, b: int, pad: int = 70) -> str:
    s, e = max(0, a - pad), min(len(text), b + pad)
    while s > 0 and text[s - 1] not in ' \n':
        s -= 1
    while e < len(text) and text[e] not in ' \n':
        e += 1
    return ('…' if s > 0 else '') + text[s:e].strip() + ('…' if e < len(text) else '')


# ---------- поиск ссылок ----------

def xref_findings(segments: list[Segment], files: list[FileStatus] | list[str],
                  docx: dict[str, Path] | None = None) -> list[Finding]:
    names = [f.name if isinstance(f, FileStatus) else str(f) for f in files] or sorted({s.file for s in segments})
    att = _attachments(names, segments)
    if not att:                     # приложений в пакете не распознали: оглавления нет, не гадаем
        return []
    att_files = set().union(*att.values())
    main_files = [n for n in names if n not in att_files]
    points = _points(segments, docx or {})

    missing_att: dict[str, list[Evidence]] = defaultdict(list)
    missing_pt: dict[tuple[str, str], list[Evidence]] = defaultdict(list)

    for s in segments:
        txt = s.text
        for m in ATT_REF.finditer(txt):
            if FOREIGN.match(txt[m.end():]):
                continue
            for n in _split(m.group(1)):
                if n not in att:
                    missing_att[n].append(Evidence(segment_id=s.segment_id, file=s.file, section=s.section,
                                                   quote=_quote(txt, m.start(), m.end())))
        for m in POINT_REF.finditer(txt):
            after, before = txt[m.end():], txt[:m.start()]
            if FOREIGN_AFTER.match(after) or FOREIGN_BEFORE.search(before):
                continue
            ma, mt = IN_ATT.match(after), IN_TZ.match(after)
            if ma:
                if ma.group(1) not in att:
                    continue            # само приложение отсутствует — это уже карточка про приложение
                targets = sorted(att[ma.group(1)])
            elif mt and s.file in att_files:
                targets = main_files
            else:
                targets = [s.file]
            have = set().union(*(points.get(t, set()) for t in targets)) if targets else set()
            if len(have) < MIN_POINTS:
                continue
            for n in _split(m.group('nums')):
                if not _exists(n, have):
                    key = (n, ' + '.join(targets))
                    missing_pt[key].append(Evidence(segment_id=s.segment_id, file=s.file, section=s.section,
                                                    quote=_quote(txt, m.start(), m.end())))

    have_att = ', '.join(f'№ {n} ({", ".join(sorted(att[n]))})' for n in sorted(att, key=_sort_key))
    out: list[Finding] = []
    for n in sorted(missing_att, key=_sort_key):
        ev = _dedup(missing_att[n])
        out.append(Finding(
            finding_id='', type='broken_xref', severity='warning', source='rules',
            title=f'Ссылка на приложение № {n}: такого приложения в пакете нет',
            evidence=ev[:MAX_EVIDENCE],
            calculation=f'Ссылок: {len(ev)}. В пакете есть приложения: {have_att}.',
            recommendation=f'Приложите к пакету приложение № {n} или исправьте номер в ссылке.'))
    for (n, target) in sorted(missing_pt, key=lambda k: (k[1], _sort_key(k[0]))):
        ev = _dedup(missing_pt[(n, target)])
        have = set().union(*(points.get(t, set()) for t in target.split(' + ')))
        out.append(Finding(
            finding_id='', type='broken_xref', severity='review', source='rules',
            title=f'Ссылка на п. {n}: такого пункта в «{target}» нет',
            evidence=ev[:MAX_EVIDENCE],
            calculation=f'Ссылок: {len(ev)}. {_what_is_there(n, have, target)}',
            recommendation='Проверьте номер пункта: возможно, нумерация сдвинулась при правке или текст скопирован '
                           'из другого ТЗ.'))
    return out


def _what_is_there(n: str, have: set[str], target: str) -> str:
    parent = n.rsplit('.', 1)[0] if '.' in n else ''
    if parent and _exists(parent, have):
        sib = sorted((h for h in have if h.rsplit('.', 1)[0] == parent and h.count('.') == n.count('.')), key=_sort_key)
        if sib:
            return f'В разделе {parent} есть пункты: {", ".join(sib[:15])}{" …" if len(sib) > 15 else ""}.'
        return f'Раздел {parent} есть, но подпунктов в нём не видно.'
    top = sorted({h.split('.')[0] for h in have}, key=int)
    return f'Раздела {n.split(".")[0]} в файле нет; разделы: {_ranges(top)}.'


def _dedup(ev: list[Evidence]) -> list[Evidence]:
    seen, out = set(), []
    for e in ev:
        if (e.segment_id, e.quote) not in seen:
            seen.add((e.segment_id, e.quote))
            out.append(e)
    return out
