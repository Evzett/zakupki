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

from ..contracts import Evidence, Finding, Fix, NormRef, Segment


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


OPEN_TAIL = re.compile(r'\s*,?\s+и\s+(?:др|т\.\s*д|т\.\s*п)\.?\s*$', re.I)
QUALITY_WORD = re.compile(r'\b(?:высок\w+\s+качеств\w*|современн\w+|оптимальн\w+|хорош\w+\s+качеств\w*|'
                          r'наивысш\w+\s+качеств\w*)', re.I)


def _doc_norms(segments: list[Segment], target_files: set[str], norms: list[NormRef] | None,
               limit: int = 4) -> tuple[list[str], list[str]]:
    """Действующие нормы из тех же файлов и из остального пакета — чтобы предлагать конкретные ГОСТ/СП."""
    in_file: list[str] = []
    in_pkg: list[str] = []
    seen: set[str] = set()
    if norms:
        for n in norms:
            if n.status in ('cancelled', 'replaced') or n.code in seen:
                continue
            seen.add(n.code)
            n_files = {m.split('#', 1)[0] for m in n.mentions if '#' in m}
            if target_files & n_files:
                in_file.append(n.code)
            else:
                in_pkg.append(n.code)
    else:
        for seg in segments:
            for m in NORM_REF.finditer(seg.text):
                code = re.sub(r'\s+', ' ', m.group(0)).strip()
                if code in seen:
                    continue
                seen.add(code)
                if seg.file in target_files:
                    in_file.append(code)
                else:
                    in_pkg.append(code)
    return in_file[:limit], (in_file + in_pkg)[:limit]


def _open_list_fixes(ev: list[Evidence], seg_map: dict[str, Segment]) -> list[Fix]:
    out: list[Fix] = []
    for e in ev:
        seg = seg_map.get(e.segment_id)
        text = seg.text if seg else e.quote
        m = OPEN_TAIL.search(text)
        if not m:
            continue
        start = max(0, m.start() - 28)
        old = text[start:]
        kept = text[start:m.start()].rstrip(' ,;')
        if not kept or old == kept:
            continue
        new = kept + ('.' if text.rstrip().endswith('.') and not kept.endswith('.') else '')
        out.append(Fix(file=e.file, segment_id=e.segment_id, old=old, new=new,
                       why='Закрыть открытый перечень нормативных документов (убрать «и др.»)',
                       verified=True, check_note='закрыт открытый перечень', source='rules'))
    return out


def _build_recommendation(rule: Rule, ev: list[Evidence], file_norms: list[str],
                          pkg_norms: list[str], fixes: list[Fix]) -> str:
    cand = file_norms or pkg_norms
    joined = ', '.join(cand)
    scope = 'этого файла' if file_norms else 'этого пакета'
    if rule.key == 'open_list':
        lines = ['Варианты замены:']
        if fixes:
            lines.append(f'1) Закрыть перечень — убрать «и др.» («{fixes[0].old}» → «{fixes[0].new}»).')
        else:
            lines.append('1) Закрыть перечень — убрать «и др.» / «и т. д.» в конце списка.')
        if cand:
            lines.append(f'2) Дополнить список конкретными нормами из {scope}: {joined}.')
        else:
            lines.append('2) Дополнить список конкретными ГОСТ / СП с номером и годом.')
        return '\n'.join(lines)
    if rule.key == 'other_docs':
        lines = ['Варианты замены:',
                 '1) Удалить отсылку «и иным нормативным документам», оставив закрытый перечень.']
        if cand:
            lines.append(f'2) Заменить на конкретные нормы из {scope}: {joined}.')
        else:
            lines.append('2) Перечислить конкретные документы (ГОСТ, СП, ФЗ) с номером и годом.')
        return '\n'.join(lines)
    if rule.key in ('unnamed_standards', 'current_standards', 'regulating_docs'):
        if cand:
            return '\n'.join([
                f'Варианты замены (по нормам из {scope}):',
                f'1) Заменить на конкретный перечень: «в соответствии с {joined}».',
                '2) Сослаться на раздел ТЗ с полным перечнем норм вместо общей фразы.',
                '3) Указать измеримый показатель с единицей и границей («не менее / не более …»).',
            ])
        return '\n'.join([
            'Варианты замены:',
            '1) Указать конкретные ГОСТ / СП / ТУ с номером и годом, применимые к объекту закупки.',
            '2) Заменить общую отсылку измеримыми показателями с единицей и границей («не менее / не более …»).',
        ])
    if rule.key == 'quality_words':
        words = list(dict.fromkeys(m.group(0) for e in ev for m in QUALITY_WORD.finditer(e.quote)))[:3]
        w_str = ', '.join(f'«{w}»' for w in words) if words else 'оценочную формулировку'
        lines = [f'Варианты замены для {w_str}:',
                 '1) Удалить оценочное слово, если требования уже заданы цифрами.',
                 '2) Заменить проверяемым показателем: класс точности / срок службы (не менее …) / '
                 'год выпуска (не ранее …).']
        if cand:
            lines.append(f'3) Указать соответствие конкретной норме из {scope}: {joined}.')
        return '\n'.join(lines)
    return rule.rec


def vague_findings(segments: list[Segment], use_llm: bool = False, model: str | None = None,
                   max_places: int = 8, norms: list[NormRef] | None = None) -> list[Finding]:
    hits: dict[tuple[str, str], list[tuple[Segment, str]]] = defaultdict(list)
    rules: dict[str, Rule] = {r.key: r for r in RULES}
    seg_map = {s.segment_id: s for s in segments}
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
        file_norms, pkg_norms = _doc_norms(segments, set(files), norms)
        fixes = _open_list_fixes(ev, seg_map) if rule.key == 'open_list' else []
        rec = _build_recommendation(rule, ev, file_norms, pkg_norms, fixes)
        findings.append(Finding(
            finding_id='', type='vague_requirement', severity='review', source='rules', title=rule.title,
            evidence=ev,
            calculation=(f'Нет конкретного документа или измеримого показателя: {total} мест'
                         + (f' в {len(files)} файлах' if len(files) > 1 else '')),
            recommendation=rec,
            fixes=fixes))
    return findings
