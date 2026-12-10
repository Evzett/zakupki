"""Решение ФАС в пакете: эталон «что уже признано нарушением» (ZAKUP-123).

Если среди файлов лежит решение комиссии ФАС по жалобе на эту закупку:
1. файл не проверяется как часть ТЗ (это не документ заказчика);
2. модель достаёт из решения нарушения, признанные обоснованными, с цитатой из документации, если она приведена;
3. каждое нарушение сверяется с замечаниями ревизора — нашёл ли он его сам (stats['fas']: X из Y);
4. ненайденное, у которого цитата дословно есть в пакете, добавляется замечанием «Признано нарушением в решении ФАС».
"""
from __future__ import annotations

import logging
import re

from . import config
from .contracts import Evidence, Finding, Segment

log = logging.getLogger('reviser.fas')

# УФАС без «России» и «ФАС России» (ZAKUP-123/125: решение Марийского УФАС по ИБП в .odt)
MARK = re.compile(r'антимонопольн\w+\s+служб|\bУФАС\b|\bФАС\s+России\b', re.I)
DECISION = re.compile(r'\bР\s*Е\s*Ш\s*Е\s*Н\s*И\s*Е\b|решени\w+\s+по\s+делу|рассмотрев\s+жалоб|по\s+результатам\s+рассмотрения\s+жалоб', re.I)
# Жалоба участника адресована в ФАС и просит «по результатам рассмотрения жалобы» — это не решение (ZAKUP-125:
# на пакете 0373100072126001547 доводы жалобы шли как «признанные нарушения»). У решения есть комиссия.
COMMISSION = re.compile(r'\bКомисси[яюи]\b', re.I)
COMPLAINT_TITLE = re.compile(r'^\s*Ж\s*А\s*Л\s*О\s*Б\s*А(?:\s+на\b.*)?\s*$', re.I)
COMPLAINT_ASK = re.compile(r'прошу\s+(?:признать|выдать|приостановить|провести|обязать)', re.I)

PROMPT = """Это решение комиссии ФАС по жалобе на закупку. Выпиши нарушения в документации закупки, \
которые комиссия признала обоснованными (доводы жалобы, признанные необоснованными, не включай).

Для каждого: суть нарушения одним предложением; дословная цитата из документации закупки, если она приведена \
в решении (иначе пусто); 3–6 ключевых слов, по которым это место можно найти в ТЗ.

Каждое нарушение — один раз, даже если комиссия повторяет его в нескольких местах решения.

Ответ — только JSON: {"violations": [{"summary": "...", "tz_quote": "...", "keywords": ["...", "..."]}]}"""


COMPLAINT_NAME = re.compile(r'жалоб|предписан|уведомлен', re.I)
COMPLAINT_HEAD = re.compile(r'\bЖ\s*А\s*Л\s*О\s*Б\s*А\b|\bП\s*Р\s*Е\s*Д\s*П\s*И\s*С\s*А\s*Н\s*И\s*Е\b')
TITLE_DECISION = re.compile(r'\bР\s*Е\s*Ш\s*Е\s*Н\s*И\s*Е\b')


def is_fas_decision(segments: list[Segment]) -> bool:
    if not segments:
        return False
    # жалоба тоже пишет «антимонопольная служба» и «рассмотреть жалобу» — её доводы не решение комиссии.
    # Решение узнаём по заголовку «РЕШЕНИЕ», который стоит раньше слова «ЖАЛОБА», и не по имени файла «Жалоба…»
    if COMPLAINT_NAME.search(segments[0].file.rsplit('/', 1)[-1]):
        return False
    head = ' '.join(s.text for s in segments[:60])[:6000]
    if not (MARK.search(head) and DECISION.search(head)):
        return False
    title, complaint = TITLE_DECISION.search(head), COMPLAINT_HEAD.search(head)
    return not (complaint and (not title or complaint.start() < title.start()))


PAPER = re.compile(r'\bП\s*Р\s*Е\s*Д\s*П\s*И\s*С\s*А\s*Н\s*И\s*Е\b|\bЖ\s*А\s*Л\s*О\s*Б\s*А\b|\bУведомлени\w+\s+о\s+поступлении\s+жалобы', re.I)


def is_fas_paper(segments: list[Segment]) -> bool:
    """Жалоба, предписание, уведомление ФАС — тоже не документы заказчика: не проверяем их как ТЗ."""
    head = ' '.join(s.text for s in segments[:60])[:6000]
    return bool(PAPER.search(head) and (MARK.search(head) or re.search(r'44-ФЗ|контрактной системе', head)))


def split_decisions(segments: list[Segment]) -> tuple[list[Segment], dict[str, list[Segment]]]:
    """Отделить решения ФАС от документов закупки: (сегменты ТЗ, {файл решения: его сегменты})."""
    by_file: dict[str, list[Segment]] = {}
    for s in segments:
        by_file.setdefault(s.file, []).append(s)
    decisions = {f: segs for f, segs in by_file.items() if is_fas_decision(segs)}
    papers = {f for f, segs in by_file.items() if f not in decisions and is_fas_paper(segs)}
    rest = [s for s in segments if s.file not in decisions and s.file not in papers]
    split_decisions.papers = papers
    return rest, decisions


def _words(s: str) -> set[str]:
    return {w[:6] for w in re.findall(r'[а-яёa-z0-9]{4,}', s.lower().replace('ё', 'е'))}


def extract_violations(segs: list[Segment], model: str | None = None, usage: dict | None = None) -> list[dict]:
    from .extract.llm import _parse_json, make_client
    usage = usage if usage is not None else {}
    text = '\n'.join(s.text for s in segs)[:120000]
    r = make_client().chat.completions.create(
        model=model or config.LLM_MODEL, temperature=0, max_tokens=4000, timeout=config.SEMANTIC_CALL_TIMEOUT,
        response_format={'type': 'json_object'},
        messages=[{'role': 'system', 'content': PROMPT}, {'role': 'user', 'content': text}])
    if r.usage:
        usage['cost'] = usage.get('cost', 0.0) + float(getattr(r.usage, 'cost', 0) or 0)
    data = _parse_json(r.choices[0].message.content or '{}')
    return [v for v in (data.get('violations') or []) if isinstance(v, dict) and v.get('summary')]


MATCH = """Тебе даны нарушения из решения ФАС по закупке (V…) и замечания, которые ревизор нашёл в ТЗ этой закупки (F…).
Для каждого нарушения укажи замечание, которое говорит о том же требовании ТЗ (тот же параметр или пункт: вес, размеры,
метод стерилизации и т. п.), даже если формулировка и обоснование другие. Если такого замечания нет — null.
Одно замечание может закрывать только одно нарушение.
Засчитывай, только если замечание называет ту же проблему. Замечание про другое (например, нет приложения, а нарушение —
не применён КТРУ) — не засчитывай, даже если тема рядом. Сомневаешься — null: лучше честное «не найдено».
Ответ — только JSON: {"matches": [{"v": "V1", "f": "F3"}, {"v": "V2", "f": null}]}"""


def _llm_match(violations: list[dict], findings: list[Finding], model: str | None, usage: dict) -> list[str | None] | None:
    """Сопоставление моделью: слова решения и замечания часто разные («избыточное требование к весу» и
    «вес перчатки — нестандартная характеристика»). None — модель не ответила, тогда сверяем по словам."""
    from .extract.llm import _parse_json, make_client
    if not findings or not violations:
        return [None] * len(violations)
    fs = '\n'.join(f'{f.finding_id}: {f.title} | цитаты: ' + ' / '.join(e.quote[:150] for e in f.evidence[:3])
                   for f in findings)
    vs = '\n'.join(f'V{i + 1}: {v.get("summary", "")} | цитата из ТЗ: {v.get("tz_quote", "")[:200]}'
                   for i, v in enumerate(violations))
    try:
        r = make_client().chat.completions.create(
            model=model or config.LLM_MODEL, temperature=0, max_tokens=1500, timeout=config.SEMANTIC_CALL_TIMEOUT,
            response_format={'type': 'json_object'},
            messages=[{'role': 'system', 'content': MATCH},
                      {'role': 'user', 'content': f'Нарушения:\n{vs}\n\nЗамечания ревизора:\n{fs}'}])
        if r.usage:
            usage['cost'] = usage.get('cost', 0.0) + float(getattr(r.usage, 'cost', 0) or 0)
        data = _parse_json(r.choices[0].message.content or '{}')
    except Exception as e:  # noqa: BLE001
        log.warning('сопоставление с решением ФАС моделью не удалось', extra={'error': repr(e)[:200]})
        return None
    if not isinstance(data.get('matches'), list):    # ответ не по формату — сверяем по словам
        return None
    ids = {f.finding_id for f in findings}
    out: list[str | None] = [None] * len(violations)
    used: set[str] = set()
    for m in data.get('matches') or []:
        try:
            i = int(str(m.get('v', '')).lstrip('Vv')) - 1
        except ValueError:
            continue
        fid = m.get('f')
        if 0 <= i < len(out) and fid in ids and fid not in used:
            out[i] = fid
            used.add(fid)
    return out


def _locate(quote: str, segments: list[Segment]) -> Segment | None:
    q = re.sub(r'\s+', ' ', quote.lower().replace('ё', 'е')).strip(' .«»"')
    if len(q) < 12:
        return None
    for s in segments:
        if q[:200] in re.sub(r'\s+', ' ', s.text.lower().replace('ё', 'е')):
            return s
    return None


def _add_missing(v: dict, found: Finding | None, item: dict, fname: str, findings: list[Finding],
                 segments: list[Segment], extra: list[Finding]) -> None:
    """Нарушение, которое ревизор сам не нашёл, но цитата из ТЗ есть в пакете, — добавить замечанием."""
    if found:
        return
    seg = _locate(v.get('tz_quote') or '', segments)
    if not seg:
        return
    # номер — тот, что замечание получит после общей перенумерации (добавочные идут в конец)
    fid = f'F{len(findings) + len(extra) + 1}'
    extra.append(Finding(finding_id=fid, type='text_conflict', severity='error',
                         title=f'Признано нарушением в решении ФАС: {v["summary"][:100]}',
                         evidence=[Evidence(segment_id=seg.segment_id, file=seg.file, section=seg.section,
                                            quote=v['tz_quote'][:300])],
                         calculation=f'Источник: {fname}', source='llm_judge',
                         recommendation='Исправить в соответствии с решением комиссии ФАС'))
    item['added'] = fid


def match_decisions(decisions: dict[str, list[Segment]], findings: list[Finding], segments: list[Segment],
                    model: str | None = None, stats: dict | None = None) -> list[Finding]:
    """Сверить нарушения из решений ФАС с замечаниями; вернуть добавочные замечания по ненайденным."""
    stats = stats if stats is not None else {}
    if not decisions:
        return []
    usage: dict = {'cost': 0.0}
    model = config.SEMANTIC_MODEL or model    # решение читаем той же моделью, что и смысловой проход
    report, extra = [], []
    used: set[str] = set()
    for fname, segs in decisions.items():
        try:
            violations = extract_violations(segs, model, usage)
        except Exception as e:  # noqa: BLE001 — решение не прочиталось: проверка ТЗ идёт как обычно
            log.warning('решение ФАС не разобрано', extra={'file': fname, 'error': repr(e)[:200]})
            report.append({'file': fname, 'error': 'не удалось разобрать'})
            continue
        by_llm = _llm_match(violations, findings, model, usage)
        for vi, v in enumerate(violations):
            if by_llm is not None:
                fid = by_llm[vi]
                found = next((f for f in findings if f.finding_id == fid), None)
                if found:
                    used.add(found.finding_id)
                item = {'file': fname, 'summary': v['summary'][:300], 'found_by': found.finding_id if found else None}
                _add_missing(v, found, item, fname, findings, segments, extra)
                report.append(item)
                continue
            # запасной путь — сверка по месту в ТЗ: ключевые слова и цитата решения против цитат замечания, а не против заголовков —
            # иначе общее «гарантийный срок не указан» «находит» любое нарушение; одно замечание закрывает одно нарушение
            key = _words(v.get('tz_quote', '') + ' ' + ' '.join(v.get('keywords') or []))
            best, score = None, 0.0
            for f in findings:
                if f.finding_id in used:
                    continue
                fw = _words(' '.join(e.quote for e in f.evidence) + ' ' + f.title)
                sc = len(key & fw) / max(1, min(len(key), 8))
                if sc > score:
                    best, score = f, sc
            found = best if score >= 0.5 else None
            if found:
                used.add(found.finding_id)
            item = {'file': fname, 'summary': v['summary'][:300], 'found_by': found.finding_id if found else None}
            _add_missing(v, found, item, fname, findings, segments, extra)
            report.append(item)
    found = sum(1 for r in report if r.get('found_by'))
    total = sum(1 for r in report if 'summary' in r)
    stats.setdefault('fas', {}).update(files=list(decisions), violations=total, found_by_reviser=found,
                                       items=report, cost_rub=round(usage['cost'], 4))
    return extra
