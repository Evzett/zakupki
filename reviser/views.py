"""Данные для экранов 02–06 из готового результата проверки (result.json, segments.json, groups.json).

Ничего не пересчитываем, кроме выгрузок Word с параметрами: ответы вкладок строятся из файлов за десятки мс.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

from .checkers.solver import _q
from .contracts import Finding, JobResult, NormRef, Requirement, Segment
from .fix import fix_text
from .texts import card_title, kind_ru, risk, short_file, sources, where

SEV_ORDER = {'error': 0, 'warning': 1, 'review': 2}
BAD_NORMS = ('cancelled', 'replaced')


@dataclass
class Loaded:
    out: Path
    result: JobResult
    segments: list[Segment]
    segs: dict[str, Segment]
    groups: list[dict]
    reqs: dict[str, Requirement]


@lru_cache(maxsize=32)
def _load(out: str, mtime: float) -> Loaded:
    p = Path(out)
    result = JobResult.model_validate_json((p / 'result.json').read_text(encoding='utf-8'))
    segments = [Segment(**s) for s in json.loads((p / 'segments.json').read_text(encoding='utf-8'))]
    gp = p / 'groups.json'
    groups = json.loads(gp.read_text(encoding='utf-8')) if gp.exists() else []
    return Loaded(p, result, segments, {s.segment_id: s for s in segments}, groups,
                  {r.req_id: r for r in result.requirements})


def load(out: Path) -> Loaded:
    """Кэш по времени изменения result.json: повторные запросы вкладок не читают файлы заново."""
    return _load(str(out), (out / 'result.json').stat().st_mtime)


# ---------- счётчики и статус пакета ----------

def is_open(f: Finding, dec: dict) -> bool:
    return (dec.get(f.finding_id) or {}).get('decision', 'open') == 'open'


def counts(res: JobResult, dec: dict) -> dict:
    open_ = [f for f in res.findings if is_open(f, dec)]
    return {'errors': sum(f.severity == 'error' for f in open_),
            'review': sum(f.severity != 'error' for f in open_),
            'scans': sum(x.status == 'skipped_graphic' for x in res.files),
            'norms_bad': sum(n.status in BAD_NORMS for n in res.norms)}


def package_status(c: dict) -> str:
    """Раздел 3 ТЗ. «Вернуть заказчику» ставится только вручную и здесь не считается."""
    if c['errors']:
        return 'has_errors'
    if c['review']:
        return 'review'
    return 'clean'


# ---------- экран 02: файлы, текст, замечания ----------

def files(ld: Loaded, dec: dict) -> list[dict]:
    per_file: dict[str, int] = {}
    for f in ld.result.findings:
        if not is_open(f, dec):
            continue
        for name in {e.file for e in f.evidence}:
            per_file[name] = per_file.get(name, 0) + 1
    fas = set(fas_files(ld))
    papers = set((ld.result.stats.get('fas') or {}).get('papers') or [])
    role = {**{n: 'fas_paper' for n in papers}, **{n: 'fas_decision' for n in fas}}
    return [{**x.model_dump(), 'short': short_file(x.name), 'findings': per_file.get(x.name, 0),
             'role': role.get(x.name)} for x in ld.result.files]


def fas_files(ld: Loaded) -> list[str]:
    """Файлы пакета, распознанные как решение ФАС (ZAKUP-123): не проверялись как ТЗ."""
    return list((ld.result.stats.get('fas') or {}).get('files') or [])


def fas_summary(ld: Loaded) -> dict | None:
    """Сверка с решением ФАС для карточки пакета: «найдено X из Y нарушений» и по каждому — кто нашёл.

    None — решения ФАС в пакете нет. violations=None — решение есть, но нарушения из него не извлекались
    (проверка без модели или решение не прочиталось).
    """
    st = ld.result.stats.get('fas') or {}
    if not st.get('files'):
        return None
    ids = {f.finding_id for f in ld.result.findings}
    def fid(x):          # замечание, которое открыть по клику: есть ли оно в результате
        return x if isinstance(x, str) and x in ids else None
    items = [{'file': i['file'], 'summary': i['summary'],
              'found_by': fid(i.get('found_by')),
              'added': bool(i.get('added')), 'added_id': fid(i.get('added'))}
             for i in st.get('items') or [] if i.get('summary')]
    return {'files': st['files'],
            'violations': st.get('violations'),
            'found': st.get('found_by_reviser'),
            'added': sum(i['added'] for i in items),
            'errors': [i['file'] for i in st.get('items') or [] if i.get('error')],
            'items': items}


def _marks(ld: Loaded, dec: dict) -> dict[str, list[dict]]:
    marks: dict[str, list[dict]] = {}
    for n, f in enumerate(ld.result.findings, 1):
        for e in f.evidence:
            marks.setdefault(e.segment_id, []).append(
                {'finding_id': f.finding_id, 'severity': f.severity, 'n': n,
                 'decision': (dec.get(f.finding_id) or {}).get('decision', 'open')})
    return marks


def segments(ld: Loaded, file: str, dec: dict, section: str | None = None) -> dict:
    if file not in {x.name for x in ld.result.files}:
        raise KeyError(file)
    marks = _marks(ld, dec)
    out = []
    for i, s in enumerate(x for x in ld.segments if x.file == file):
        if section and s.section != section:
            continue
        out.append({'segment_id': s.segment_id, 'n': i + 1, 'section': s.section, 'text': s.text, 'kind': s.loc.kind,
                    'page': s.loc.page + 1 if s.loc.kind == 'pdf' and s.loc.page is not None else None,
                    'where': where(s), 'marks': marks.get(s.segment_id, [])})
    return {'file': file, 'short': short_file(file), 'segments': out}


def _req_for(ld: Loaded, segment_id: str, quote: str) -> Requirement | None:
    cands = [r for r in ld.result.requirements if r.segment_id == segment_id]
    for r in cands:
        if r.quote and (r.quote == quote or r.quote in quote or quote in r.quote):
            return r
    return cands[0] if len(cands) == 1 else None


def value_text(r: Requirement) -> str:
    v = _q(r)
    if r.aggregate == 'each' and r.multiplier > 1:
        return f'{r.multiplier} × {v}'
    return v


def how_to_fix(f: Finding) -> dict | None:
    ok = [x for x in f.fixes if x.verified]
    if ok:
        return {'text': fix_text(f), 'verified': True, 'verified_note': ok[0].check_note or 'после правки противоречий нет',
                'fix_group': ok[0].group, 'edits': [x.model_dump() for x in ok]}
    if f.recommendation:
        return {'text': f.recommendation, 'verified': False, 'verified_note': '', 'fix_group': None, 'edits': []}
    return None


def finding_card(ld: Loaded, f: Finding, n: int, dec: dict) -> dict:
    written = []
    for e in f.evidence:
        seg = ld.segs.get(e.segment_id)
        r = _req_for(ld, e.segment_id, e.quote)
        written.append({'file': e.file, 'short': short_file(e.file), 'where': where(seg, e.section), 'quote': e.quote,
                        'value': value_text(r) if r else None, 'segment_id': e.segment_id})
    d = dec.get(f.finding_id) or {}
    return {'finding_id': f.finding_id, 'n': n, 'type': f.type, 'severity': f.severity,
            'title': card_title(f), 'title_raw': f.title, 'kind_ru': kind_ru(f),
            'what_written': written, 'calculation': f.calculation, 'how_to_fix': how_to_fix(f),
            'risk': risk(f), 'decision': d.get('decision', 'open'), 'decision_comment': d.get('comment'),
            'sources': sources(f, ld.result.norms), 'source': f.source}


def findings(ld: Loaded, dec: dict, severity: str | None = None, file: str | None = None,
             decision: str | None = None) -> list[dict]:
    sev = set(severity.split(',')) if severity else None
    dset = set(decision.split(',')) if decision else None
    out = []
    for n, f in enumerate(ld.result.findings, 1):
        if sev and f.severity not in sev:
            continue
        if file and file not in {e.file for e in f.evidence}:
            continue
        card = finding_card(ld, f, n, dec)
        if dset and card['decision'] not in dset:
            continue
        out.append(card)
    return sorted(out, key=lambda c: (c['decision'] != 'open', SEV_ORDER[c['severity']], c['n']))


# ---------- экран 03: матрица «параметр × файл» (ZAKUP-93) ----------

def _row_result(fs: list[Finding], dim: str) -> dict:
    if not fs:
        return {'text': 'совпадает', 'tone': 'ok'}
    prio = {'unit_mismatch': 0, 'arithmetic': 1, 'value_mismatch': 2, 'threshold_mismatch': 3}
    f = min(fs, key=lambda x: (SEV_ORDER[x.severity], prio.get(x.type, 9)))
    text = {'unit_mismatch': 'разные виды дней' if dim == 'duration' else 'разные единицы',
            'arithmetic': 'не сходится с составом',
            'threshold_mismatch': 'разные пороги'}.get(f.type, 'разные значения')
    return {'text': text, 'tone': 'error' if f.severity == 'error' else 'review'}


def _label(r: Requirement) -> str:
    p = r.parameter.strip()
    p = p[:1].upper() + p[1:]
    obj = r.object.strip()
    if not re.search(r'[а-яёa-z]{3}', obj, re.I) or len(obj) > 40 or obj.lower() in p.lower():
        return p                        # правила кладут в object номер пункта или заголовок раздела — не показываем
    return f'{p} ({obj})'


def _cells(ld: Loaded, order: list[str], reqs: list[Requirement], bad: set) -> list[dict | None]:
    per_file: dict[str, list[Requirement]] = {}
    for r in reqs:
        s = ld.segs.get(r.segment_id)
        if s and r not in per_file.get(s.file, []):
            per_file.setdefault(s.file, []).append(r)
    cells = []
    for name in order:
        rs = per_file.get(name)
        if not rs:
            cells.append(None)
            continue
        rs = sorted(rs, key=lambda x: (x.segment_id, x.quote) not in bad)   # первым — значение из замечания
        r = rs[0]
        cells.append({'value': value_text(r), 'where': where(ld.segs.get(r.segment_id)), 'segment_id': r.segment_id,
                      'quote': r.quote, 'bad': (r.segment_id, r.quote) in bad,
                      'more': [{'value': value_text(x), 'where': where(ld.segs.get(x.segment_id)),
                                'segment_id': x.segment_id, 'quote': x.quote,
                                'bad': (x.segment_id, x.quote) in bad} for x in rs[1:]]})
    return cells


def matrix(ld: Loaded, only: str = 'all') -> dict:
    """Строки с расхождениями — из замечаний солвера (замечания с общим требованием — одна строка),
    строки «совпадает» — из групп параметров солвера без замечаний. Таблица и карточки не расходятся."""
    order = [x.name for x in ld.result.files if x.segments]
    rows = []

    # --- расхождения: компоненты связности замечаний по общим требованиям
    solver = [f for f in ld.result.findings if f.source == 'solver']
    parent = list(range(len(solver)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    owner: dict[tuple, int] = {}
    for i, f in enumerate(solver):
        for e in f.evidence:
            k = (e.segment_id, e.quote)
            if k in owner:
                parent[find(i)] = find(owner[k])
            else:
                owner[k] = i
    comps: dict[int, list[Finding]] = {}
    for i, f in enumerate(solver):
        comps.setdefault(find(i), []).append(f)
    in_findings: set[tuple] = set()
    for fs in comps.values():
        reqs, keys = [], set()
        for f in fs:
            for e in f.evidence:
                keys.add((e.segment_id, e.quote))
                r = _req_for(ld, e.segment_id, e.quote)
                if r and r not in reqs:
                    reqs.append(r)
        in_findings |= keys
        if not reqs:
            continue
        files = {ld.segs[r.segment_id].file for r in reqs if r.segment_id in ld.segs}
        if len(files) < 2 and not any(f.type == 'arithmetic' for f in fs):
            continue                    # противоречие внутри одного файла — только в карточках
        dim = canon_dim(reqs[0])
        rows.append({'parameter': _label(reqs[0]), 'cells': _cells(ld, order, reqs, keys),
                     'result': _row_result(fs, dim),
                     'finding_ids': sorted((f.finding_id for f in fs), key=lambda x: int(x[1:]) if x[1:].isdigit() else 0)})

    # --- совпадения: группы параметров без замечаний, есть хотя бы в двух файлах
    for g in ld.groups:
        reqs = [ld.reqs[i] for i in g['req_ids'] if i in ld.reqs]
        if any((r.segment_id, r.quote) in in_findings for r in reqs):
            continue
        files = {ld.segs[r.segment_id].file for r in reqs if r.segment_id in ld.segs}
        if len(files) < 2:
            continue
        rows.append({'parameter': _label(reqs[0]), 'cells': _cells(ld, order, reqs, set()),
                     'result': {'text': 'совпадает', 'tone': 'ok'}, 'finding_ids': []})

    rows.sort(key=lambda r: ({'error': 0, 'review': 1, 'ok': 2}[r['result']['tone']], r['parameter']))
    diff = [r for r in rows if r['result']['tone'] != 'ok']
    pick = {'diff': diff, 'same': [r for r in rows if r['result']['tone'] == 'ok']}.get(only, rows)
    used = [i for i, _ in enumerate(order) if any(r['cells'][i] for r in rows)]
    for r in pick:
        r['cells'] = [r['cells'][i] for i in used]
    return {'files': [short_file(order[i]) for i in used], 'files_full': [order[i] for i in used], 'rows': pick,
            'counts': {'all': len(rows), 'diff': len(diff), 'same': len(rows) - len(diff)}}


def canon_dim(r: Requirement) -> str:
    from .checkers.units import parse_unit
    try:
        return parse_unit(r.unit).dim
    except Exception:  # noqa: BLE001
        return ''


# ---------- экран 05: НПА ----------

_YEAR = re.compile(r'[.\-–](\d{4})\s*$')    # как в checkers/norms_status.py: «СП 4.13130.2027», «ГОСТ 1-2027»


def _norm_action(n: NormRef) -> str:
    if n.status == 'replaced':
        return f'заменить на {n.replaced_by}' if n.replaced_by else 'заменить действующим документом'
    if n.status == 'cancelled':
        return 'документ отменён: убрать ссылку или заменить действующим'
    if n.status == 'not_found':
        m = _YEAR.search(n.code)
        if m and int(m.group(1)) > date.today().year:
            return 'проверьте год редакции'
        return 'не нашли в справочнике: проверьте обозначение'
    if n.status == 'unchecked':
        return 'статус не проверялся (нет сети и кэша)'
    return ''


def norms(ld: Loaded, status: str | None = None) -> dict:
    allow = set(status.split(',')) if status else None
    if allow and 'bad' in allow:
        allow |= set(BAD_NORMS)
    rank = {'cancelled': 0, 'replaced': 0, 'not_found': 1, 'unchecked': 2, 'active': 3}
    items = []
    for n in sorted(ld.result.norms, key=lambda n: (rank.get(n.status, 9), n.code)):
        if allow and n.status not in allow:
            continue
        mentions = []
        for sid in n.mentions:
            s = ld.segs.get(sid)
            if s:
                mentions.append({'file': s.file, 'short': short_file(s.file), 'where': where(s), 'segment_id': sid})
        items.append({**n.model_dump(), 'action': _norm_action(n), 'mentions': mentions})
    ns = ld.result.norms
    return {'counts': {'total': len(ns), 'bad': sum(n.status in BAD_NORMS for n in ns),
                       'not_found': sum(n.status == 'not_found' for n in ns),
                       'active': sum(n.status == 'active' for n in ns),
                       'unchecked': sum(n.status == 'unchecked' for n in ns)},
            'items': items}


# ---------- экран 06: предпросмотр и выгрузки ----------

@dataclass
class ExportOptions:
    errors: bool = True
    review: bool = True
    fixes: bool = True
    dismissed: bool = False

    def key(self, dec: dict, meta: dict | None = None) -> str:
        raw = json.dumps([self.__dict__, sorted((k, v['decision']) for k, v in dec.items()), meta or {}],
                         ensure_ascii=False, default=str)
        return hashlib.sha1(raw.encode()).hexdigest()[:12]


def selected(res: JobResult, dec: dict, opt: ExportOptions) -> JobResult:
    """Копия результата только с теми замечаниями и правками, что отмечены в «Что включить»."""
    any_decision = any(v['decision'] != 'open' for v in dec.values())
    keep = []
    for f in res.findings:
        d = (dec.get(f.finding_id) or {}).get('decision', 'open')
        if d == 'dismissed' and not opt.dismissed:
            continue
        if f.severity == 'error' and not opt.errors or f.severity != 'error' and not opt.review:
            continue
        f = f.model_copy(deep=True)
        if not opt.fixes or (any_decision and d != 'accepted'):
            f.fixes = []
        keep.append(f)
    return res.model_copy(update={'findings': keep})


def preview(ld: Loaded, pkg: dict, dec: dict, opt: ExportOptions) -> dict:
    res = selected(ld.result, dec, opt)
    rows = []
    for n, f in enumerate(res.findings, 1):
        places = []
        for e in f.evidence:
            w = where(ld.segs.get(e.segment_id), e.section)
            places.append(f'{short_file(e.file)}' + (f', {w}' if w else ''))
        fix = how_to_fix(f)
        rows.append({'n': n, 'finding_id': f.finding_id, 'severity': f.severity, 'title': card_title(f),
                     'where': places, 'how_to_fix': fix['text'] if fix else ''})
    files = ld.result.files
    return {'header': {'title': pkg['title'], 'purchase_number': pkg.get('purchase_number'),
                       'customer': pkg.get('customer'),
                       'files_checked': sum(x.status in ('parsed', 'converted') for x in files),
                       'files_scans': sum(x.status == 'skipped_graphic' for x in files),
                       'files_total': len(files)},
            'rows': rows, 'options': opt.__dict__}


def scope_text(opt: ExportOptions) -> str:
    parts = [x for x, on in (('ошибки', opt.errors), ('предупреждения и «на проверку»', opt.review),
                             ('готовые правки', opt.fixes), ('отклонённые «не ошибка»', opt.dismissed)) if on]
    return ', '.join(parts) or 'ничего не выбрано'


def export(ld: Loaded, dec: dict, opt: ExportOptions, meta: dict | None = None) -> Path:
    """Собрать report.docx и review/ под текущие решения; кэш — по хешу параметров, решений и шапки отчёта.

    meta — шапка сводного отчёта из пакета: title, purchase_number, customer, checked_at.
    """
    from .report import write_review, write_summary

    d = ld.out / 'exports' / opt.key(dec, meta)
    if (d / 'report.docx').exists():
        return d
    rsp = ld.out / 'review_src.json'
    review_src = {k: Path(v) for k, v in json.loads(rsp.read_text(encoding='utf-8')).items()} if rsp.exists() else {}
    res = selected(ld.result, dec, opt)
    d.mkdir(parents=True, exist_ok=True)
    write_review(res, ld.segments, review_src, d / 'review')
    write_summary(res, d / 'report.docx', ld.segments, {**(meta or {}), 'scope': scope_text(opt)})
    return d
