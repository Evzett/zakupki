"""Текстовые разночтения без чисел (CHK-11, ZAKUP-21).

Куратор просит ловить не только числа, но и расхождения по тексту: одно и то же условие
сформулировано в разных файлах по-разному. Пример из «Хеты»: монтаж здания
«силами Подрядчика и/или с привлечением третьих лиц» (основное ТЗ) против
«силами Подрядчика» (Приложение 1, табл. 2, п. 2).

Принцип тот же, что и в остальном ревизоре: число и расчёт считает детерминированный солвер,
а здесь, где сравнивать нечего кроме смысла, работает LLM-судья — но осторожно:
1. Берём сегменты с обязательственной лексикой (подрядчик, силами, монтаж, за счёт, срок…) —
   там, где живут такие разночтения, и отсекаем справочный текст и голые ссылки на НПА.
2. bge-m3 ранжирует кросс-файловые пары по близости формулировки; берём не более 30 самых близких
   (ограничение по времени на пакет). Полностью совпадающий текст — не конфликт, такие пары пропускаем.
3. LLM-судья по каждой паре возвращает «противоречат ли условия: да/нет + две точные цитаты».
   Количественные расхождения (их ловит солвер) судья не трогает — чтобы не задваивать замечания.
4. Замечание помечается severity='review' («на проверку») и source='llm_judge': это подсказка эксперту,
   а не детерминированная ошибка. Решение остаётся за человеком.
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import logging
import math
import re
import time

from ..contracts import Evidence, Finding, Segment

log = logging.getLogger('reviser.text_conflict')

# Лексика условий/обязательств: где обычно и встречаются текстовые разночтения.
OBLIGATION = re.compile(
    r'подрядчик|поставщик|исполнител|заказчик|субподряд|третьих?\s+лиц|'
    r'силами|за\s+счет|своими\s+силами|привлечени|'
    r'монтаж|демонтаж|выполня|осуществля|обеспечива|производ\w*\s+работ|'
    r'обязан|должн|вправе|не\s+допуска|запреща|разреша|'
    r'гаранти|срок|поставк|доставк|ввод\w*\s+в\s+эксплуатац|'
    r'за\s+свой\s+счет|за\s+счет\s+подрядчик|включа\w*\s+в\s+(?:цену|стоимост)',
    re.I)
# Голая ссылка на НПА или номер пункта — не условие.
NORM_ONLY = re.compile(r'^\W*(?:ГОСТ|СП|СНиП|СанПиН|ПУЭ|СО|п\.?|пункт|приложени|табл)\b', re.I)

MIN_LEN = 20            # слишком короткий фрагмент не о чём судить
MAX_LEN = 600           # огромные абзацы/склеенные таблицы судья не осилит аккуратно
SIM_FLOOR = 0.55        # ниже этой близости bge-m3 пары заведомо о разном — не тратим судью
MAX_PAIRS = 30          # потолок пар на пакет: уложиться по времени (требование куратора)

JUDGE_SYSTEM = (
    'Ты ревизор технического задания госзакупки (44-ФЗ). Тебе дают два фрагмента из РАЗНЫХ файлов '
    'одного пакета, которые описывают, похоже, одно и то же условие. Определи, ПРОТИВОРЕЧАТ ли они '
    'друг другу по смыслу: кто выполняет работы, какими силами, за чей счёт, что входит в обязанность, '
    'что разрешено или запрещено, объём и порядок условия.\n'
    'НЕ считай противоречием: разные числа, сроки, мощности, количества и единицы — их проверяет '
    'отдельный расчёт, не ты. Одинаковые по смыслу или дополняющие формулировки — тоже не противоречие.\n'
    'Верни ТОЛЬКО JSON: {"conflict": true|false, "quote_a": "<дословная цитата из фрагмента A>", '
    '"quote_b": "<дословная цитата из фрагмента B>", "reason": "<в чём расхождение, кратко>"}. '
    'Цитаты бери дословно из соответствующего фрагмента. Если противоречия нет — conflict=false.')


def _cos(a, b) -> float:
    s = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return s / (na * nb + 1e-12)


def _norm(text: str) -> str:
    return re.sub(r'\s+', ' ', text.lower().replace('ё', 'е')).strip()


def _candidates(segments: list[Segment]) -> list[Segment]:
    out = []
    for s in segments:
        t = (s.text or '').strip()
        if not (MIN_LEN <= len(t) <= MAX_LEN):
            continue
        if NORM_ONLY.match(t) or not OBLIGATION.search(t):
            continue
        out.append(s)
    return out


def _pairs(cands: list[Segment], vecs: list) -> list[tuple[Segment, Segment, float]]:
    """Кросс-файловые пары, отсортированные по близости bge-m3; совпадающий текст отбрасываем."""
    idx = {s.segment_id: i for i, s in enumerate(cands)}
    pairs = []
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            a, b = cands[i], cands[j]
            if a.file == b.file:
                continue
            if _norm(a.text) == _norm(b.text):
                continue                                    # дословная копия условия — не разночтение
            c = _cos(vecs[idx[a.segment_id]], vecs[idx[b.segment_id]])
            if c >= SIM_FLOOR:
                pairs.append((a, b, c))
    pairs.sort(key=lambda p: p[2], reverse=True)
    return pairs


def _parse(text: str) -> dict | None:
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', (text or '').strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r'\{.*\}', text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                return None
        return None


def _quote(said: str, seg: Segment) -> str:
    """Цитата судьи, если она дословно есть в сегменте; иначе — текст сегмента целиком."""
    said = (said or '').strip().strip('«»"')
    if said and _norm(said) in _norm(seg.text):
        return said
    return seg.text.strip()


def _judge(client, model: str, a: Segment, b: Segment) -> dict | None:
    user = (f'Фрагмент A (файл: {a.file}; раздел: {a.section[:80]}):\n{a.text}\n\n'
            f'Фрагмент B (файл: {b.file}; раздел: {b.section[:80]}):\n{b.text}')
    msgs = [{'role': 'system', 'content': JUDGE_SYSTEM}, {'role': 'user', 'content': user}]
    kw = {'response_format': {'type': 'json_object'}}
    for attempt in range(2):
        try:
            r = client.chat.completions.create(model=model, messages=msgs, temperature=0, max_tokens=300, **kw)
        except Exception as exc:  # noqa: BLE001
            if attempt == 0 and 'response_format' in str(exc).lower():
                kw = {}
                continue
            return None
        return _parse(r.choices[0].message.content or '')
    return None


def text_conflict_findings(segments: list[Segment], use_llm: bool = True, model: str | None = None,
                           client=None, max_pairs: int = MAX_PAIRS, deadline: float | None = None,
                           stats: dict | None = None) -> list[Finding]:
    """LLM-судья по близким кросс-файловым парам. Любой сбой модели/эмбеддингов — пустой результат,
    остальные проверки от этого не страдают."""
    if not use_llm:
        return []
    from .. import config
    from ..extract.embed import embed_texts
    from ..extract.llm import make_client
    if not config.LLM_API_KEY:
        return []
    model = model or config.LLM_MODEL
    cands = _candidates(segments)
    if len(cands) < 2:
        return []
    try:
        client = client or make_client()
    except Exception:  # noqa: BLE001
        return []
    vecs = embed_texts([(s.norm or s.text) for s in cands], client)
    if not vecs:
        return []
    pairs = _pairs(cands, vecs)[:max_pairs]
    if stats is not None:
        stats['text_conflict'] = {'candidates': len(cands), 'pairs': len(pairs), 'conflicts': 0}

    findings: list[Finding] = []
    seen: set[tuple[str, str]] = set()
    deadline_ts = time.perf_counter() + (deadline if deadline is not None else config.EXTRACT_DEADLINE)
    ex = cf.ThreadPoolExecutor(max_workers=config.LLM_CONCURRENCY)
    try:
        futs = {ex.submit(_judge, client, model, a, b): (a, b) for a, b, _ in pairs}
        for fut, (a, b) in futs.items():
            remaining = deadline_ts - time.perf_counter()
            try:
                res = fut.result(timeout=max(0.0, remaining))
            except (cf.TimeoutError, Exception):  # noqa: BLE001
                continue
            if not res or not res.get('conflict'):
                continue
            qa, qb = _quote(res.get('quote_a', ''), a), _quote(res.get('quote_b', ''), b)
            if _norm(qa) == _norm(qb):
                continue                                    # судья не нашёл различия в цитатах — пропускаем
            key = tuple(sorted((a.segment_id, b.segment_id)))
            if key in seen:
                continue
            seen.add(key)
            reason = (res.get('reason') or '').strip()
            findings.append(Finding(
                finding_id='', type='text_conflict', severity='review', source='llm_judge',
                title=f'Текстовое разночтение: {reason[:90]}' if reason else 'Текстовое разночтение между файлами',
                evidence=[Evidence(segment_id=a.segment_id, file=a.file, section=a.section, quote=qa),
                          Evidence(segment_id=b.segment_id, file=b.file, section=b.section, quote=qb)],
                calculation=f'LLM-судья (bge-m3 + {model}): условие сформулировано по-разному в «{a.file}» и «{b.file}»'
                            + (f'. {reason}' if reason else ''),
                recommendation='Проверить вручную: согласовать формулировку условия во всех файлах пакета '
                               '(ч. 1–2 ст. 33 44-ФЗ)'))
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    if stats is not None:
        stats['text_conflict']['conflicts'] = len(findings)
    log.info('текстовые разночтения: пар %d, конфликтов %d', len(pairs), len(findings))
    return findings
