"""Готовые правки к документам Word. Два вида, оба ложатся исправлением (w:del/w:ins), которое
заказчик принимает одной кнопкой в Word:

* Фича 19 — правка противоречий: предлагаем (LLM или правила), перепроверяем солвером, вставляем.
  Замечания с общими фрагментами правим ВМЕСТЕ (в «Хете» три связанных срока гарантии).
* ZAKUP-89 (Ф2) — замена отменённого/заменённого НПА действующим: источник замены — NormRef.replaced_by
  со страницы стандарта или таблица SNIP_REPLACEMENTS для старых СНиП.

Два типа правок используют разные структуры: противоречия — contracts.Fix (здесь SolverFix: с полем
file, проверкой солвером и т. п.), замены НПА — локальный Fix (segment_id/old/new). Оба применяются
исправлениями Word и могут соседствовать в одном документе.
"""
from __future__ import annotations

import concurrent.futures as cf
import copy
import itertools
import re
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.run import Run

from .checkers.solver import check
from .checkers.units import fmt, to_canon
from .contracts import Finding, Fix as SolverFix, NormRef, Requirement, Segment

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


# ========================= Фича 19: правка противоречий (SolverFix) =========================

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


def propose_rules(fs: list[Finding], reqs: list[Requirement], segs: dict[str, Segment]) -> list[SolverFix]:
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
            out.append(SolverFix(file=segs[sid].file, segment_id=sid, old=m.group(0), new=new,
                                 why=f'Привести к значению из файла {segs[base_id].file}', source='rules'))
    return out


def propose_llm(fs: list[Finding], segs: dict[str, Segment], client, model: str) -> list[SolverFix]:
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
        out.append(SolverFix(file=segs[sid].file, segment_id=sid, old=old, new=new, why=str(d.get('why', ''))[:300],
                             source='llm'))
    return out


# ---------- проверка солвером ----------

def verify(fixes: list[SolverFix], fs: list[Finding], reqs: list[Requirement], segments: list[Segment], extract) -> None:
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
            return extract_batch(client, model, batch, st)[0]   # (требования, ответил_ли)
    else:
        from .extract.rules import extract_rules as extract
        client = None

    def one(fs: list[Finding]) -> list[SolverFix]:
        tries = ([propose_llm(fs, segs, client, model)] if use_llm else []) + [propose_rules(fs, reqs, segs)]
        best: list[SolverFix] = []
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
            dtx = OxmlElement('w:delText')
            dtx.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
            dtx.text = wt.text
            wt.addprevious(dtx)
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
    mark = (f.fixes[0].check_note or 'проверена солвером') if ok else 'не подтверждена солвером — проверьте вручную'
    edits = '; '.join(f'{x.file}: «{x.old}» → «{x.new}»' for x in f.fixes)
    return f'Предлагаемая правка ({mark}): {edits}'


# ========================= ZAKUP-89: замена отменённого НПА (локальный Fix) =========================

AUTHOR = 'ИИ-ревизор'

# Старые СНиП, которым standartgost.ru не отдаёт «Заменён на». Актуальные своды правил — из перечня
# Минстроя (постановление Правительства РФ № 985 и приказы Минстроя). Ключ нормализован _key().
SNIP_REPLACEMENTS: dict[str, str] = {
    'снип 41-01-2003': 'СП 60.13330.2020',      # Отопление, вентиляция и кондиционирование воздуха
    'снип 41-02-2003': 'СП 124.13330.2012',     # Тепловые сети
    'снип 23-01-99': 'СП 131.13330.2020',       # Строительная климатология
    'снип 23-02-2003': 'СП 50.13330.2012',      # Тепловая защита зданий
    'снип 2.01.07-85': 'СП 20.13330.2016',      # Нагрузки и воздействия
    'снип 2.04.01-85': 'СП 30.13330.2020',      # Внутренний водопровод и канализация зданий
    'снип 2.04.02-84': 'СП 31.13330.2021',      # Водоснабжение. Наружные сети и сооружения
    'снип 2.04.03-85': 'СП 32.13330.2018',      # Канализация. Наружные сети и сооружения
    'снип 2.03.11-85': 'СП 28.13330.2017',      # Защита строительных конструкций от коррозии
    'снип ii-7-81': 'СП 14.13330.2018',         # Строительство в сейсмических районах
    'снип 21-01-97': 'СП 112.13330.2011',       # Пожарная безопасность зданий и сооружений
    'снип 2.04.05-91': 'СП 60.13330.2020',      # заменён через СНиП 41-01-2003 -> СП 60.13330
}


@dataclass
class Fix:
    """Правка «старое обозначение -> новое» на конкретном сегменте (замена отменённого НПА)."""
    segment_id: str
    old: str                       # как написано в тексте (из NormRef.raw)
    new: str                       # действующее обозначение
    reason: str = ''
    source: str = 'norm_replacement'


def _key(code: str) -> str:
    return re.sub(r'\s+', ' ', (code or '').strip().lower())


def replacement_for(norm: NormRef) -> str | None:
    """Чем заменить НПА: сначала replaced_by со страницы, иначе таблица СНиП. None — замены нет."""
    if norm.status not in ('cancelled', 'replaced'):
        return None
    new = (norm.replaced_by or '').strip()
    if not new:
        new = SNIP_REPLACEMENTS.get(_key(norm.code), '')
    new = new.strip()
    if not new or _key(new) == _key(norm.code):
        return None
    return new


def build_fixes(norms: list[NormRef], segments: list[Segment]) -> list[Fix]:
    """Правки для всех отменённых/заменённых НПА, у которых известна замена."""
    by_id = {s.segment_id: s for s in segments}
    fixes: list[Fix] = []
    for n in norms:
        new = replacement_for(n)
        if not new:
            continue
        verb = 'заменён' if n.status == 'replaced' else 'отменён'
        for sid in n.mentions:
            seg = by_id.get(sid)
            if not seg:
                continue
            raw = next((r for r in n.raw if r and r in seg.text),
                       n.code if n.code in seg.text else None)
            if not raw:
                continue
            fixes.append(Fix(segment_id=sid, old=raw, new=new,
                             reason=f'{n.code} {verb} → {new}'))
    return fixes


def _rpr_of(paragraph) -> object | None:
    r = paragraph._p.find(qn('w:r'))
    return r.find(qn('w:rPr')) if r is not None else None


def _plain_run(text: str, rpr) -> object:
    r = OxmlElement('w:r')
    if rpr is not None:
        r.append(deepcopy(rpr))
    t = OxmlElement('w:t')
    t.set(qn('xml:space'), 'preserve')
    t.text = text
    r.append(t)
    return r


def _revision(tag: str, cid: int, author: str, when: str) -> object:
    el = OxmlElement(tag)           # w:ins или w:del
    el.set(qn('w:id'), str(cid))
    el.set(qn('w:author'), author)
    el.set(qn('w:date'), when)
    return el


def _del_run(text: str, rpr) -> object:
    r = OxmlElement('w:r')
    if rpr is not None:
        r.append(deepcopy(rpr))
    dt_ = OxmlElement('w:delText')
    dt_.set(qn('xml:space'), 'preserve')
    dt_.text = text
    r.append(dt_)
    return r


_CONTENT = {qn('w:r'), qn('w:ins'), qn('w:del'), qn('w:hyperlink')}


def _plan(full: str, repl: list[tuple[str, str]]) -> list[tuple[int, int, str, str]]:
    """Непересекающиеся замены в тексте абзаца: [(start, end, old, new)], слева направо."""
    spans: list[tuple[int, int, str, str]] = []
    for old, new in repl:
        if not old:
            continue
        start = 0
        while True:
            pos = full.find(old, start)
            if pos < 0:
                break
            if not any(a < pos + len(old) and pos < b for a, b, _, _ in spans):
                spans.append((pos, pos + len(old), old, new))
                break
            start = pos + 1
    spans.sort()
    return spans


def _apply_para(paragraph, repl: list[tuple[str, str]], ids, author: str, when: str) -> int:
    """Внести ВСЕ замены абзаца одной перестройкой: иначе второе исправление затрёт первое.

    Текст Word.text не включает содержимое w:ins/w:del, поэтому повторная перестройка уже
    исправленного абзаца теряет прежние правки — собираем абзац заново за один проход.
    """
    full = paragraph.text
    spans = _plan(full, repl)
    if not spans:
        return 0
    rpr = _rpr_of(paragraph)
    p = paragraph._p
    for child in list(p):           # сносим прогоны, сохраняя w:pPr и прочую разметку абзаца
        if child.tag in _CONTENT:
            p.remove(child)
    cursor = 0
    for a, b, old, new in spans:
        if a > cursor:
            p.append(_plain_run(full[cursor:a], rpr))
        dele = _revision('w:del', next(ids), author, when)
        dele.append(_del_run(old, rpr))
        p.append(dele)
        ins = _revision('w:ins', next(ids), author, when)
        ins.append(_plain_run(new, rpr))
        p.append(ins)
        cursor = b
    if cursor < len(full):
        p.append(_plain_run(full[cursor:], rpr))
    return len(spans)


def apply_fixes(doc, fixes: list[Fix], segments: list[Segment], author: str = AUTHOR) -> int:
    """Внести правки в открытый python-docx Document исправлениями Word. Вернуть число внесённых.

    Правки одного абзаца применяются вместе — несколько отменённых НПА в одном абзаце не затирают
    друг друга."""
    from .report import _locate      # ленивый импорт: report импортирует fix

    segs = {s.segment_id: s for s in segments}
    when = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    ids = itertools.count(9000)      # с запасом от id комментариев/прочих правок
    by_seg: dict[str, list[tuple[str, str]]] = {}
    order: list[str] = []
    for fx in fixes:
        if fx.segment_id not in by_seg:
            by_seg[fx.segment_id] = []
            order.append(fx.segment_id)
        if (fx.old, fx.new) not in by_seg[fx.segment_id]:
            by_seg[fx.segment_id].append((fx.old, fx.new))
    applied = 0
    for sid in order:
        seg = segs.get(sid)
        para = _locate(doc, seg) if seg else None
        if para is not None:
            applied += _apply_para(para, by_seg[sid], ids, author, when)
    return applied
