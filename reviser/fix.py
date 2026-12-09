"""Фича 19: готовая правка к замечаниям — предлагаем, проверяем солвером, вставляем исправлением Word.

Замечания, у которых общие фрагменты текста, правим ВМЕСТЕ: в «Хете» три срока гарантии
(20 календарных, 30 дней, 14 рабочих) связаны, и правка одной пары создаёт новое противоречие с третьим.

1. Предложение. LLM получает все фрагменты группы и расчёты солвера и возвращает набор минимальных
   замен {"edits": [{"fragment", "old", "new"}], "why"}. Без LLM правила приводят значения группы
   к значению из основного документа (разные значения, пороги, виды дней).
2. Проверка. Подменяем текст фрагментов, заново извлекаем требования ТЕМ ЖЕ экстрактором и гоняем
   солвер. Набор «проверен», только если все противоречия группы ушли и к исправленным фрагментам
   не появилось новых замечаний. LLM ничего не решает: решает солвер.
3. Вывод. Проверенные правки ложатся в копии исходных .docx как исправления (w:del / w:ins),
   заказчик принимает их одной кнопкой в Word.
"""
from __future__ import annotations

import concurrent.futures as cf
import copy
import re
from datetime import datetime, timezone

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.run import Run

from .checkers.solver import check
from .checkers.units import fmt, to_canon
from .contracts import Finding, Fix, Requirement, Segment

FIXABLE = {'arithmetic', 'value_mismatch', 'threshold_mismatch', 'unit_mismatch'}
MAIN_FILE = re.compile(r'описание объекта', re.I)

SYSTEM_FIX = """Ты редактор технического задания госзакупки (44-ФЗ). Ревизор нашёл противоречия между фрагментами
пакета документов. Предложи МИНИМАЛЬНЫЕ правки, после которых не останется ни одного из перечисленных противоречий
и не появится новых. Верни ТОЛЬКО JSON:
{"edits": [{"fragment": <номер фрагмента>, "old": "<дословная подстрока фрагмента>", "new": "<замена>"}],
 "why": "<одно-два коротких предложения: к чему приводим и почему>"}

Правила:
- old — точная подстрока фрагмента (те же пробелы и знаки), как можно короче, но с числом и единицей.
  Если после числа стоит число словами в скобках — «14 (четырнадцати)», — включи его в old и поправь в new.
- Однотипные сроки и значения приводи к ОДНОМУ значению и ОДНОМУ виду дней во всех фрагментах группы.
  За основу бери основное описание объекта закупки или самый строгий для поставщика вариант.
- Арифметика (N единиц × мощность меньше суммарного требования): поправь мощность единицы или количество
  так, чтобы сумма была не меньше требования. Округляй мощность вверх до двух знаков.
- Не меняй ничего, кроме спорных значений. Не добавляй новых требований. Числа пиши с десятичной запятой."""


# ---------- группы связанных замечаний ----------

def _pair(f: Finding) -> frozenset:
    return frozenset(e.segment_id for e in f.evidence)


def groups(findings: list[Finding]) -> list[list[Finding]]:
    todo = [f for f in findings if f.type in FIXABLE and len(f.evidence) >= 2]
    parent = list(range(len(todo)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, j in ((i, j) for i in range(len(todo)) for j in range(i + 1, len(todo))):
        if _pair(todo[i]) & _pair(todo[j]):
            parent[root(i)] = root(j)
    out: dict[int, list[Finding]] = {}
    for i, f in enumerate(todo):
        out.setdefault(root(i), []).append(f)
    return list(out.values())


def _group_segs(fs: list[Finding]) -> list[str]:
    ids: list[str] = []
    for f in fs:
        for e in f.evidence:
            if e.segment_id not in ids:
                ids.append(e.segment_id)
    return ids


# ---------- предложение правок ----------

def _num_variants(v: float) -> list[str]:
    s = fmt(v)
    return list(dict.fromkeys([s, s.replace(',', '.'), str(int(v)) if v == int(v) else s]))


def _value_phrase(text: str, r: Requirement) -> re.Match | None:
    """Число требования + необязательное «(словами)» + необязательная единица как в тексте."""
    unit = re.escape(r.unit.strip()).replace(r'\ ', r'\s+')
    for n in _num_variants(r.value):
        m = re.search(rf'(?<![\d,.]){re.escape(n)}(?![\d])(?:\s*\([^)]{{1,40}}\))?(?:\s*(?P<unit>{unit}))?', text, re.I)
        if m:
            return m
    return None


def _req_for(fs: list[Finding], sid: str, reqs: list[Requirement]) -> Requirement | None:
    quotes = {e.quote for f in fs for e in f.evidence if e.segment_id == sid}
    cand = [r for r in reqs if r.segment_id == sid]
    return next((r for r in cand if r.quote in quotes), cand[0] if cand else None)


def propose_rules(fs: list[Finding], reqs: list[Requirement], segs: dict[str, Segment]) -> list[Fix]:
    if any(f.type == 'arithmetic' for f in fs):
        return []                                   # что править в арифметике — количество или мощность — решает человек
    ids = [i for i in _group_segs(fs) if i in segs]
    base_id = next((i for i in ids if MAIN_FILE.search(segs[i].file)), ids[0] if ids else None)
    base = _req_for(fs, base_id, reqs) if base_id else None
    if not base:
        return []
    bq = to_canon(base.value, base.unit)[1]
    out = []
    for sid in ids:
        r = _req_for(fs, sid, reqs)
        if sid == base_id or not r:
            continue
        q = to_canon(r.value, r.unit)[1]
        if q.dim != bq.dim:
            return []
        m = _value_phrase(segs[sid].text, r)
        if not m or (not m.group('unit') and (q.factor != bq.factor or q.kind != bq.kind)):
            return []                               # без единицы в тексте не можем честно сменить единицу
        new = f'{fmt(base.value)} {base.unit}' if m.group('unit') else fmt(base.value)
        if m.group(0) != new:
            out.append(Fix(file=segs[sid].file, segment_id=sid, old=m.group(0), new=new,
                           why=f'Привести к значению из файла {segs[base_id].file}', source='rules'))
    return out


def propose_llm(fs: list[Finding], segs: dict[str, Segment], client, model: str) -> list[Fix]:
    from .extract.llm import _parse_json
    ids = [i for i in _group_segs(fs) if i in segs]
    frag = '\n\n'.join(f'Фрагмент {k} (файл: {segs[i].file}; раздел: {segs[i].section[:80]}):\n{segs[i].text[:900]}'
                        for k, i in enumerate(ids))
    probs = '\n'.join(f'- {f.title}: {f.calculation}' for f in fs)
    try:
        r = client.chat.completions.create(model=model, temperature=0, max_tokens=900,
                                           response_format={'type': 'json_object'},
                                           messages=[{'role': 'system', 'content': SYSTEM_FIX},
                                                     {'role': 'user', 'content': f'Противоречия:\n{probs}\n\n{frag}'}])
        d = _parse_json(r.choices[0].message.content or '')
    except Exception:  # noqa: BLE001 — нет правки, замечания остаются как были
        return []
    out = []
    for e in d.get('edits') or []:
        try:
            sid = ids[int(e.get('fragment'))]
        except (TypeError, ValueError, IndexError):
            return []
        old, new = str(e.get('old', '')), str(e.get('new', ''))
        if not old or old == new or segs[sid].text.count(old) != 1:
            return []                               # правка должна однозначно ложиться в текст документа
        out.append(Fix(file=segs[sid].file, segment_id=sid, old=old, new=new, why=str(d.get('why', ''))[:300],
                       source='llm'))
    return out


# ---------- проверка солвером ----------

def verify(fixes: list[Fix], fs: list[Finding], reqs: list[Requirement], segments: list[Segment], extract) -> None:
    """Проставляет fixes[*].verified и check_note. extract(list[Segment]) — тот же экстрактор, что в конвейере."""
    def done(ok: bool, note: str):
        for x in fixes:
            x.verified, x.check_note = ok, note

    if not fixes:
        return
    pairs = {_pair(f) for f in fs}
    control = check(reqs, segments)                 # без эмбеддингов: так же будет и после правки
    seen = {_pair(x) for x in control} & pairs
    if not seen:
        return done(False, 'солвер не может перепроверить эти замечания без эмбеддингов — проверьте вручную')
    touched = {x.segment_id for x in fixes}
    edited, new_segs = [], []
    for s in segments:
        if s.segment_id in touched:
            text = s.text
            for x in fixes:
                if x.segment_id == s.segment_id:
                    if text.count(x.old) != 1:
                        return done(False, 'правка не ложится в текст однозначно')
                    text = text.replace(x.old, x.new, 1)
            s = s.model_copy(update={'text': text})
            new_segs.append(s)
        edited.append(s)
    new_reqs = extract(new_segs)
    for i, r in enumerate(new_reqs):
        r.req_id = f'fix{i}'
    if {r.segment_id for r in new_reqs} != touched:
        return done(False, 'после правки требование не извлеклось — проверьте вручную')
    after = check([r for r in reqs if r.segment_id not in touched] + new_reqs, edited)
    still = [x for x in after if _pair(x) in seen]
    old_keys = {(x.type, _pair(x)) for x in control}
    new_touch = [x for x in after if _pair(x) & touched and (x.type, _pair(x)) not in old_keys]
    if still:
        return done(False, f'после правки осталось: {still[0].title}')
    if new_touch:
        return done(False, f'правка создаёт новое замечание: {new_touch[0].title}')
    part = '' if seen == pairs else f' (перепроверено {len(seen)} из {len(pairs)} замечаний)'
    done(True, 'солвер перепроверил: противоречия ушли, новых нет' + part)


def propose_fixes(findings: list[Finding], reqs: list[Requirement], segments: list[Segment],
                  use_llm: bool, model: str | None = None) -> dict:
    segs = {s.segment_id: s for s in segments}
    gs = groups(findings)
    if use_llm:
        from . import config
        from .extract.llm import LLMStats, extract_batch, make_client
        client, model = make_client(), model or config.LLM_MODEL
        st = LLMStats()

        def extract(batch):
            return extract_batch(client, model, batch, st)
    else:
        from .extract.rules import extract_rules as extract
        client = None

    def one(fs: list[Finding]) -> list[Fix]:
        tries = ([propose_llm(fs, segs, client, model)] if use_llm else []) + [propose_rules(fs, reqs, segs)]
        best: list[Fix] = []
        for fixes in tries:
            verify(fixes, fs, reqs, segments, extract)
            if fixes and fixes[0].verified:
                return fixes
            best = best or fixes
        return best

    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        results = list(ex.map(one, gs))
    made = verified = 0
    for k, (fs, fixes) in enumerate(zip(gs, results), 1):
        for x in fixes:
            x.group = f'P{k}'
        made += bool(fixes)
        verified += bool(fixes and fixes[0].verified)
        for f in fs:
            own = [x for x in fixes if x.segment_id in _pair(f)]
            f.fixes = own or list(fixes)
    return {'groups': len(gs), 'proposed': made, 'verified': verified}


# ---------- исправление Word (track changes) ----------

_rev_id = [9000]


def _next_id() -> str:
    _rev_id[0] += 1
    return str(_rev_id[0])


def _rev(tag: str, author: str, date: str):
    el = OxmlElement(tag)
    el.set(qn('w:id'), _next_id())
    el.set(qn('w:author'), author)
    el.set(qn('w:date'), date)
    return el


def _clone_run(run: Run, text: str) -> Run:
    el = copy.deepcopy(run._r)
    r = Run(el, run._parent)
    r.text = text
    return r


def apply_tracked_change(paragraph, old: str, new: str, author: str = 'ИИ-ревизор') -> bool:
    """Заменить old на new в абзаце как исправление Word: удалённое — w:del, вставленное — w:ins.

    Работает с текстом, разбитым на несколько w:r. Возвращает False, если old в абзаце не найден.
    """
    runs = [r for r in paragraph.runs]
    texts = [r.text for r in runs]
    full = ''.join(texts)
    start = full.find(old)
    if start < 0 or not old:
        return False
    end = start + len(old)
    date = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    pos, first_mid, last_mid = 0, None, None
    for run, t in zip(runs, texts):
        a, b = pos, pos + len(t)
        pos = b
        if b <= start or a >= end or not t:
            continue
        ls, le = max(start, a) - a, min(end, b) - a
        pre, mid, post = t[:ls], t[ls:le], t[le:]
        anchor = run._r
        if pre:
            p = _clone_run(run, pre)
            anchor.addprevious(p._r)
        d = _rev('w:del', author, date)
        m = _clone_run(run, mid)
        for wt in m._r.findall(qn('w:t')):
            dt = OxmlElement('w:delText')
            dt.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
            dt.text = wt.text
            wt.addprevious(dt)
            m._r.remove(wt)
        d.append(m._r)
        anchor.addprevious(d)
        first_mid = first_mid if first_mid is not None else (d, run)
        last_mid = d
        if post:
            q = _clone_run(run, post)
            anchor.addprevious(q._r)
        anchor.getparent().remove(anchor)
    if last_mid is None:
        return False
    ins = _rev('w:ins', author, date)
    ins.append(_clone_run(first_mid[1], new)._r)
    last_mid.addnext(ins)
    return True


def fix_text(f: Finding) -> str:
    if not f.fixes:
        return ''
    ok = f.fixes[0].verified
    mark = 'проверена солвером' if ok else 'не подтверждена солвером — проверьте вручную'
    edits = '; '.join(f'{x.file}: «{x.old}» → «{x.new}»' for x in f.fixes)
    return f'Предлагаемая правка ({mark}): {edits}'
