"""Неизмеримые формулировки без конкретного показателя (фича 14, ZAKUP-68).

По ст. 33 44-ФЗ требование должно позволять проверить соответствие товара. «Изготовлено в соответствии
со стандартами, показателями, утверждёнными на данный вид Товара» — каких именно? Такие места — повод
для жалобы и запроса разъяснений.

1. Словарь правил (ниже): каждое правило — регулярное выражение, короткий заголовок и что исправить.
   Правила подобраны на пакете «Хета»: общие юридические фразы («в соответствии с действующим
   законодательством») и договорные («товар ненадлежащего качества») НЕ флагаем — это не характеристика.
2. Если в том же предложении есть конкретный документ (ГОСТ 30735-2001, СП 89.13330.2016) — это не размытость.
3. Одно замечание на правило: все места (во всех файлах) — в цитатах карточки.
4. Необязательное подтверждение локальной моделью (use_llm): «есть ли в предложении проверяемый показатель?».
   Модель только убирает ложные срабатывания, новых замечаний не добавляет.
Уровень — «на проверку» (review), не «ошибка».
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from ..contracts import Evidence, Finding, Segment


@dataclass(frozen=True)
class Rule:
    key: str
    rx: str
    title: str
    rec: str
    needs_no_ref: bool = True       # правило не срабатывает, если в предложении есть конкретный документ
    whole: bool = False             # проверять весь абзац, а не предложение (в кавычках названий ГОСТ есть точки)


RULES = [
    Rule('unnamed_standards', r'стандарт\w*,?\s+показател\w*,?\s+утвержд\w*\s+на\s+данн\w+\s+вид',
         'Ссылка на неназванные стандарты «утверждённые на данный вид товара»',
         'Указать конкретные стандарты (ГОСТ, ТУ с номером) или измеримые показатели, которым должен '
         'соответствовать товар (ч. 1 ст. 33 44-ФЗ)'),
    Rule('open_list', r'(?:«[^»]{3,}»|\d{4})\s*,?\s+и\s+(?:др|т\.\s*д|т\.\s*п)\.?\s*$',
         'Открытый перечень нормативных документов («и др.»)',
         'Закрыть перечень: перечислить все документы, которым должен соответствовать товар; «и др.» '
         'не позволяет участнику понять требования', needs_no_ref=False, whole=True),
    Rule('other_docs', r'\bи(?:ли)?\s+ин\w+\s+нормативн\w+\s+документ',
         'Отсылка к «иным нормативным документам» без перечня',
         'Перечислить конкретные документы или удалить отсылку'),
    Rule('current_standards', r'(?:соответствовать|в соответствии с)\s+действующ\w+\s+(?:стандарт|норм\w*\s+и\s+правил|норм)',
         'Требование соответствовать «действующим стандартам» без указания каких',
         'Указать конкретные стандарты (ГОСТ, СП с номером и годом) или измеримые показатели'),
    Rule('regulating_docs', r'в соответствии с нормативн\w+ документ\w+,?\s+регламентирующ',
         'Ссылка на «нормативные документы, регламентирующие …» без названия',
         'Назвать документы (ГОСТ, СП, СанПиН с номером), по которым разрабатывается документация'),
    Rule('quality_words', r'\b(?:высок\w+\s+качеств\w*|современн\w+|оптимальн\w+|хорош\w+\s+качеств\w*|'
                          r'наивысш\w+\s+качеств\w*)',
         'Качественная оценка без измеримого показателя',
         'Заменить оценку («современный», «высокого качества») измеримой характеристикой с единицей '
         'и границей («не менее …»)'),
]

# Конкретный документ в предложении: тогда «в соответствии с …» не размыто
NORM_REF = re.compile(r'\b(?:ГОСТ(?:\s+Р)?|СП|СНиП|СанПиН|ТУ|СО|ПУЭ|ФНП)\s*[\d.]+[-–]\d{2,4}|'
                      r'(?:Федеральн\w+ закон|ФЗ)\s*(?:от\s+[\d.]+\s*)?№\s*\d+|\d+-ФЗ', re.I)
SENT_SPLIT = re.compile(r'(?<=[.;!?])\s+(?=[А-ЯЁA-Z«—–-])')


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENT_SPLIT.split(text) if s.strip()]


def _norm(s: str) -> str:
    s = re.sub(r'\bсо\b', 'с', s.lower().replace('ё', 'е'))
    return re.sub(r'[^а-яa-z0-9]+', ' ', s).strip()


def _confirm_llm(items: list[tuple[Rule, str]], model: str | None) -> list[bool]:
    """Локальная модель: True — показателя нет (замечание оставить). Любой сбой — оставляем всё."""
    try:
        from ..extract.llm import make_client
        from .. import config
        client = make_client()
        out = []
        for rule, sent in items:
            r = client.chat.completions.create(
                model=model or config.LLM_MODEL, temperature=0, max_tokens=5,
                messages=[{'role': 'system', 'content': 'Ты проверяешь техническое задание госзакупки (44-ФЗ). '
                           'Ответь одним словом: ДА — если в предложении нет конкретного проверяемого показателя '
                           'или названного документа (ГОСТ, СП с номером), НЕТ — если есть.'},
                          {'role': 'user', 'content': sent}])
            out.append(not (r.choices[0].message.content or '').strip().upper().startswith('НЕТ'))
        return out
    except Exception:  # noqa: BLE001 — модель недоступна: правила остаются как есть
        return [True] * len(items)


def vague_findings(segments: list[Segment], use_llm: bool = False, model: str | None = None,
                   max_places: int = 8) -> list[Finding]:
    hits: dict[tuple[str, str], list[tuple[Segment, str]]] = defaultdict(list)
    rules: dict[str, Rule] = {r.key: r for r in RULES}
    for seg in segments:
        for sent in sentences(seg.text):
            low = sent.lower().replace('ё', 'е')
            for rule in RULES:
                if rule.whole:
                    continue
                if not re.search(rule.rx, low):
                    continue
                if rule.needs_no_ref and NORM_REF.search(sent):
                    continue
                hits[(rule.key, _norm(sent))].append((seg, sent))
                break                                   # одно предложение — одно правило
        for rule in RULES:
            if rule.whole and re.search(rule.rx, seg.text.lower().replace('ё', 'е')):
                hits[(rule.key, _norm(seg.text))].append((seg, seg.text.strip()))

    keys = list(hits)
    if use_llm and keys:
        sure = {'unnamed_standards', 'open_list', 'other_docs', 'current_standards'}   # шаблон однозначный — модель не спрашиваем
        ask = [k for k in keys if k[0] not in sure]
        keep = _confirm_llm([(rules[k[0]], hits[k][0][1]) for k in ask], model) if ask else []
        keys = [k for k in keys if k[0] in sure] + [k for k, ok in zip(ask, keep) if ok]

    by_rule: dict[str, list[Evidence]] = defaultdict(list)
    for key in keys:
        for seg, sent in hits[key]:
            if len(by_rule[key[0]]) < max_places:
                by_rule[key[0]].append(Evidence(segment_id=seg.segment_id, file=seg.file,
                                                section=seg.section, quote=sent))
    findings: list[Finding] = []
    for rule in RULES:
        ev = by_rule.get(rule.key)
        if not ev:
            continue
        total = sum(len(hits[k]) for k in keys if k[0] == rule.key)
        files = sorted({e.file for e in ev})
        findings.append(Finding(
            finding_id='', type='vague_requirement', severity='review', source='rules', title=rule.title,
            evidence=ev,
            calculation=(f'Нет конкретного документа или измеримого показателя: {total} мест'
                         + (f' в {len(files)} файлах' if len(files) > 1 else '')),
            recommendation=rule.rec))
    return findings
