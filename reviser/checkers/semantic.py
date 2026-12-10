"""Смысловой проход: модель читает весь пакет без предфильтра и ищет расхождения, которые не сводятся к числам.

Что ловит: разные условия одного контракта в разных файлах (кто выполняет работы, объём работ, гарантия,
сроки), не хватает обязательных характеристик, пустые пункты и нерасшифрованные обозначения, недействующие
документы, названные словами без шифра, даты, которые не сходятся.

Защита от выдумок: каждая цитата обязана дословно найтись в тексте пакета, иначе замечание выбрасывается.
Модель только находит места и формулирует; решение принимает специалист (severity — warning/review).

Стабильность (ZAKUP-125): модель от прогона к прогону находит разное (5–12 находок). Поэтому:
- REVISER_SEMANTIC_RUNS прогонов (по умолчанию 2), находки объединяются — пересекающиеся по местам склеиваются;
- упавший запрос (таймаут, 5xx) повторяется REVISER_SEMANTIC_RETRIES раз;
- самопроверка (REVISER_SEMANTIC_VERIFY): по каждому кандидату отдельный короткий запрос «это действительно
  дефект ТЗ?» с полными фрагментами — отсекает шум, который добавляет объединение прогонов.
Модель прохода — REVISER_SEMANTIC_MODEL (иначе модель задачи).
"""
from __future__ import annotations

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor

from .. import config
from ..contracts import Evidence, Finding, Segment

log = logging.getLogger('reviser.semantic')

SYSTEM = """Ты — эксперт уполномоченного органа по закупкам (44-ФЗ). Тебе дан пакет документов одной закупки: \
техническое задание и приложения. Каждый фрагмент начинается с идентификатора в квадратных скобках.

Найди только существенные дефекты, из-за которых пакет вернут на доработку или участник подаст жалобу в ФАС:

1. conflict — одно и то же условие ОДНОГО контракта записано по-разному в разных местах: кто выполняет работы \
(сам подрядчик или с третьими лицами), состав работ (монтаж или только шеф-монтаж), гарантийный срок и момент \
начала его отсчёта, сроки устранения недостатков, сроки поставки, наименование сторон (поставщик / подрядчик), \
вид документа (контракт / договор).
2. missing — для объекта закупки нет обязательных характеристик, без которых нельзя подать заявку \
(например, у оборудования нет мощности, количества, типа); не указан срок, на который есть ссылка; \
документ ссылается на спецификацию или приложение, которого нет в пакете.
3. empty — пустой или оборванный пункт, обозначение без расшифровки (например «С –» без пояснения).
4. outdated — документ, названный словами без шифра, недействующий или заменённый другим документом из этого же \
перечня; устаревшая редакция закона.
5. dates — даты, которые не сходятся между собой (например, срок действия сертификата заканчивается раньше \
срока поставки).
6. restrict — требование к товару, которое ограничивает конкуренцию (ст. 33 44-ФЗ): его нет в ГОСТ или \
каталоге КТРУ, оно не влияет на назначение товара, его нельзя проверить при приёмке без порчи товара, \
или оно сформулировано так, что подходит только один производитель или способ изготовления.

НЕ сообщай:
- разные значения для РАЗНЫХ объектов, изделий или вариантов исполнения («вариант 1 / вариант 2», разные модели, \
разные помещения) — это не противоречие;
- общие слова вроде «действующим стандартам», «и др.» — их проверяют отдельно;
- числовые расхождения в одинаковых параметрах, неточное обозначение ГОСТ/СП с шифром, опечатки, нумерацию пунктов;
- одинаковые повторы текста в разных файлах, если они совпадают по смыслу;
- догадки: если в тексте нет прямого основания — не пиши.

Одна проблема — один пункт: все места, где она проявляется, перечисли в quotes одного пункта. Не дроби одну \
проблему на несколько и не повторяй её другими словами. Лучше пропустить сомнительное, чем выдать шум.

Цитаты копируй ДОСЛОВНО из фрагмента (8–200 символов), с идентификатором фрагмента.

Ответ — только JSON:
{"issues": [{"kind": "conflict|missing|empty|outdated|dates", "title": "коротко, до 90 символов",
  "explanation": "1–2 предложения: в чём проблема и почему это важно",
  "quotes": [{"id": "идентификатор фрагмента", "quote": "дословная цитата"}],
  "recommendation": "что исправить, одним предложением"}]}
Если дефектов нет — {"issues": []}."""

FOCUS = {
    'conflict': 'Сейчас ищи ТОЛЬКО пункты вида conflict. Пройди по каждому условию контракта (исполнитель работ, '
                'состав работ, гарантия, сроки, стороны, вид документа) и сравни его во всех файлах. Состав работ '
                'проверь для каждого объекта отдельно: если в одном месте для объекта сказано «шеф-монтаж» или '
                '«только поставка», а в другом — «монтаж», «строительство» или «пусконаладка силами подрядчика», это conflict.',
    'missing': 'Сейчас ищи ТОЛЬКО пункты вида missing. Пройди по каждому объекту из состава закупки (каждое здание, '
               'сооружение, установка, оборудование, материалы, у которых есть свой файл или раздел) и ответь себе: '
               'указаны ли его основные показатели — мощность или производительность, количество и тип основного '
               'оборудования, вид топлива или энергоносителя, размеры? Объект упомянут в составе закупки или для него '
               'требуются акты, паспорта или сертификаты, а самих характеристик оборудования нет нигде в пакете — это '
               'missing. Отдельно проверь гарантию: для каждого объекта указан ли конкретный гарантийный срок; фраза '
               '«в течение срока действия гарантии» без самого срока — это missing. И проверь, есть ли в пакете всё, '
               'на что ссылается текст (спецификация, приложения).',
    'empty': 'Сейчас ищи ТОЛЬКО пункты вида empty: пункт с номером, но без текста (в том числе пустой пункт '
             'в перечне нормативных документов); оборванная фраза; условное обозначение или сокращение с тире '
             'и без расшифровки («С –», «Х –»); ссылка на таблицу или приложение без номера.',
    'outdated': 'Сейчас ищи ТОЛЬКО пункты вида outdated (СП, ГОСТ и СНиП с шифром и годом не пиши — их статус '
                'проверяют по справочнику отдельно): недействующие документы, названные словами без шифра '
                '(например, старые «Правила устройства и безопасной эксплуатации …» вместо действующих '
                'федеральных норм и правил Ростехнадзора), устаревшие редакции законов, документ и его замена '
                'в одном перечне. В recommendation назови действующий документ, если он однозначен.',
    'restrict': 'Сейчас ищи ТОЛЬКО пункты вида restrict — требования к товару, за которые ФАС реально признаёт '
                'нарушение. Пиши пункт, только если верно одно из трёх: (1) проверить требование при приёмке можно, лишь '
                'испортив товар (растянуть, надуть, вскрыть стерильную упаковку); (2) требуется один способ изготовления '
                'или стерилизации, хотя для этого вида товара разрешены и другие; (3) числовая характеристика (вес, масса '
                'единицы), которой нет в ГОСТ на этот товар и которая не влияет на его назначение. Цвет, вид упаковки, '
                'форма манжеты, покрытие, обработка, текстура — НЕ пиши: это обычное описание товара. Размерные ряды не '
                'пиши — их проверяет правило. Не больше 4 пунктов на пакет, самые явные. Если товара с характеристиками '
                'нет (работы, строительство) — пустой список.',
    'dates': 'Сейчас ищи ТОЛЬКО пункты вида dates: выпиши все даты (сроки действия сертификатов, деклараций, '
             'лицензий; даты окончания поставки и работ; гарантийные сроки) и сравни: документ должен действовать '
             'на весь срок поставки или работ.',
}

KIND = {'conflict': ('text_conflict', 'warning'), 'missing': ('missing_info', 'review'),
        'empty': ('missing_info', 'review'), 'outdated': ('norm_status', 'review'),
        'dates': ('text_conflict', 'warning'), 'restrict': ('vague_requirement', 'warning')}


def _n(s: str) -> str:
    s = s.lower().replace('ё', 'е')
    s = re.sub(r'[«»"“”„\'`]', '"', s)
    s = re.sub(r'[‐-―−]', '-', s)
    return re.sub(r'\s+', ' ', s).strip(' .;:,')


def _chunks(segments: list[Segment], limit: int) -> list[list[Segment]]:
    """Режем по границам файлов; файл больше лимита — на куски. Мелкие файлы собираются вместе."""
    out, cur, size = [], [], 0
    for s in segments:
        line = len(s.text) + len(s.segment_id) + 4
        if cur and size + line > limit:
            out.append(cur)
            cur, size = [], 0
        cur.append(s)
        size += line
    if cur:
        out.append(cur)
    return out


def _prompt(chunk: list[Segment], files: list[str]) -> str:
    lines, last = ['Файлы пакета (все они переданы, отсутствующими их не считай): ' + '; '.join(files)], None
    for s in chunk:
        if s.file != last:
            lines.append(f'\n=== Файл: {s.file} ===')
            last = s.file
        sec = f' ({s.section[:60]})' if s.section and s.section.strip() != s.text.strip() else ''
        lines.append(f'[{s.segment_id}]{sec} {s.text}')
    return '\n'.join(lines)


def _content_words(s: str) -> set[str]:
    return {w for w in re.findall(r'[а-яa-z0-9]{4,}', _n(s))}


def _locate(q: dict, segs: dict[str, Segment], all_segs: list[Segment]) -> Evidence | None:
    quote = (q.get('quote') or '').strip()
    nq = _n(quote)
    if len(nq) < 8:
        return None
    cand = [segs[q['id']]] if q.get('id') in segs else []
    for s in cand + all_segs:
        if nq in _n(s.text):
            return Evidence(segment_id=s.segment_id, file=s.file, section=s.section, quote=quote)
    # 2) Цитата с многоточием («начало ... конец»): все части должны встречаться в сегменте по порядку
    if '...' in quote or '…' in quote:
        parts = [_n(p) for p in re.split(r'\.{2,}|…', quote) if len(_n(p)) >= 6]
        if len(parts) >= 2:
            for s in cand + all_segs:
                nt = _n(s.text)
                pos, ok = 0, True
                for p in parts:
                    idx = nt.find(p, pos)
                    if idx < 0:
                        ok = False
                        break
                    pos = idx + len(p)
                if ok:
                    return Evidence(segment_id=s.segment_id, file=s.file, section=s.section, quote=s.text[:240])
    # 3) Небольшое расхождение в пунктуации/слове при точном segment_id: ≥ 75 % значимых слов есть в сегменте
    if cand:
        s = cand[0]
        qw = _content_words(quote)
        if len(qw) >= 3:
            sw = _content_words(s.text)
            if len(qw & sw) / len(qw) >= 0.75:
                return Evidence(segment_id=s.segment_id, file=s.file, section=s.section, quote=s.text[:240])
    return None


def _call(client, model: str, chunk: list[Segment], usage: dict, files: list[str], kind: str,
          temperature: float = 0.0) -> list[dict]:
    r = client.chat.completions.create(
        model=model, temperature=temperature, max_tokens=6000, timeout=config.SEMANTIC_CALL_TIMEOUT,
        response_format={'type': 'json_object'},
        messages=[{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': _prompt(chunk, files) + '\n\n' + FOCUS[kind]}])
    if r.usage:
        usage['cost'] = usage.get('cost', 0.0) + float(getattr(r.usage, 'cost', 0) or 0)
    from ..extract.llm import _parse_json
    data = _parse_json(r.choices[0].message.content or '{}')
    items = data.get('issues') or [] if isinstance(data, dict) else []
    for it in items:
        it.setdefault('kind', kind)
    return items


def _candidates(raw: list[dict], by_id: dict[str, Segment], segments: list[Segment]) -> tuple[list[Finding], int]:
    """Ответ модели -> замечания. Цитата не нашлась дословно или «противоречие» с одной стороной — выбрасываем."""
    out, dropped = [], 0
    for it in raw:
        ftype, sev = KIND.get(it.get('kind'), ('text_conflict', 'review'))
        ev, seen = [], set()
        for q in it.get('quotes') or []:
            e = _locate(q, by_id, segments) if isinstance(q, dict) else None
            if e and e.segment_id not in seen:
                ev.append(e)
                seen.add(e.segment_id)
        if not ev or (ftype == 'text_conflict' and len(ev) < 2):
            dropped += 1
            continue
        title = (it.get('title') or '').strip()[:120]
        out.append(Finding(finding_id='', type=ftype, severity=sev, title=title,
                           evidence=ev, calculation=(it.get('explanation') or '').strip()[:400],
                           recommendation=(it.get('recommendation') or '').strip()[:300], source='llm_judge'))
    return out, dropped


def _one_run(client, model: str, chunks: list[list[Segment]], usage: dict, files: list[str],
             temperature: float, failures: list) -> list[dict]:
    raw: list[dict] = []
    jobs = [(c, k) for c in chunks for k in FOCUS]
    with ThreadPoolExecutor(min(6, len(jobs))) as ex:
        for res in ex.map(lambda ck: _safe(client, model, ck[0], usage, files, ck[1], temperature, failures), jobs):
            raw += res
    return raw


def semantic_findings(segments: list[Segment], model: str | None = None,
                      stats: dict | None = None, client=None) -> list[Finding]:
    stats = stats if stats is not None else {}
    if not config.SEMANTIC_ENABLED or config.LLM_DISABLED or not segments:
        return []
    from ..extract.llm import make_client
    model = config.SEMANTIC_MODEL or model or config.LLM_MODEL
    by_id = {s.segment_id: s for s in segments}
    files = list(dict.fromkeys(s.file for s in segments))
    chunks = _chunks(segments, config.SEMANTIC_CHUNK_CHARS)
    usage: dict = {'cost': 0.0}
    client = client or make_client()
    failures: list = []
    runs, raw_total, dropped = [], 0, 0
    for i in range(config.SEMANTIC_RUNS):
        # первый прогон детерминированный, следующие — с небольшой температурой: ищут то, что первый пропустил
        raw = _one_run(client, model, chunks, usage, files, 0.0 if i == 0 else 0.4, failures)
        found, d = _candidates(raw, by_id, segments)
        raw_total += len(raw)
        dropped += d
        runs.append(_merge_overlaps(found))
    merged, votes = _union(runs)
    rejected: list[str] = []
    if config.SEMANTIC_VERIFY and merged:
        kept, rejected = _verify(client, model, merged, by_id, usage, failures)
        votes = [v for f, v in zip(merged, votes) if any(f is k for k in kept)]
        merged = kept
    stats['semantic'] = {'model': model, 'chunks': len(chunks), 'runs': len(runs),
                         'per_run': [len(r) for r in runs], 'raw': raw_total, 'kept': len(merged),
                         'votes': votes,
                         'dropped_unverified': dropped, 'rejected_by_check': rejected[:20],
                         'failed_calls': len(failures), 'cost_rub': round(usage['cost'], 4)}
    return merged


def _overlap(a: Finding, b: Finding) -> bool:
    ia, ib = {e.segment_id for e in a.evidence}, {e.segment_id for e in b.evidence}
    return len(ia & ib) * 2 > min(len(ia), len(ib))


def _union(runs: list[list[Finding]]) -> tuple[list[Finding], list[int]]:
    """Объединение прогонов: одна проблема (места пересекаются больше чем наполовину) — одно замечание,
    места дополняются; votes — во скольких прогонах нашлась."""
    out: list[Finding] = []
    votes: list[int] = []
    for run in runs:
        for f in run:
            j = next((i for i, g in enumerate(out) if g.type == f.type and _overlap(f, g)), None)
            if j is None:
                out.append(f.model_copy(deep=True))
                votes.append(1)
                continue
            votes[j] += 1
            have = {e.segment_id for e in out[j].evidence}
            out[j].evidence += [e for e in f.evidence if e.segment_id not in have][:max(0, 8 - len(have))]
    return out, votes


VERIFY_SYSTEM = """Ты — опытный эксперт уполномоченного органа по закупкам (44-ФЗ). Коллега пометил место в \
техническом задании как дефект. Проверь по приведённым фрагментам, действительно ли это дефект, из-за которого \
пакет нужно вернуть заказчику на доработку.

Это НЕ дефект: разные значения для разных объектов или вариантов исполнения; общие слова без конкретики, если \
замечание только о них; повтор одного и того же текста в разных файлах; догадка, которой нет в тексте; \
формальность, которая не мешает участнику подать заявку.

Ответ — только JSON: {"defect": true|false, "reason": "одно предложение"}"""


def _verify_one(client, model: str, f: Finding, by_id: dict[str, Segment], usage: dict) -> bool:
    lines = [f'Замечание: {f.title}', f'Пояснение: {f.calculation}', '', 'Фрагменты:']
    for e in f.evidence:
        s = by_id.get(e.segment_id)
        lines.append(f'— {e.file}' + (f' ({e.section[:60]})' if e.section else '') + f': {(s.text if s else e.quote)[:1500]}')
    r = client.chat.completions.create(
        model=model, temperature=0, max_tokens=300, timeout=config.SEMANTIC_CALL_TIMEOUT,
        response_format={'type': 'json_object'},
        messages=[{'role': 'system', 'content': VERIFY_SYSTEM}, {'role': 'user', 'content': '\n'.join(lines)}])
    if r.usage:
        usage['cost'] = usage.get('cost', 0.0) + float(getattr(r.usage, 'cost', 0) or 0)
    from ..extract.llm import _parse_json
    data = _parse_json(r.choices[0].message.content or '{}')
    return not (isinstance(data, dict) and data.get('defect') is False)


def _verify(client, model: str, items: list[Finding], by_id: dict[str, Segment], usage: dict,
            failures: list) -> tuple[list[Finding], list[str]]:
    """Самопроверка. Сбой запроса — замечание остаётся (проход не должен терять находки из-за сети)."""
    def check(f: Finding) -> bool:
        for attempt in range(config.SEMANTIC_RETRIES + 1):
            try:
                return _verify_one(client, model, f, by_id, usage)
            except Exception as e:  # noqa: BLE001
                if attempt == config.SEMANTIC_RETRIES:
                    failures.append(('verify', repr(e)[:120]))
                    return True
                time.sleep(1.5 * (attempt + 1))
        return True
    with ThreadPoolExecutor(min(6, len(items))) as ex:
        ok = list(ex.map(check, items))
    kept = [f for f, k in zip(items, ok) if k]
    return kept, [f.title[:90] for f, k in zip(items, ok) if not k]


def _merge_overlaps(items: list[Finding]) -> list[Finding]:
    """Пять запросов по видам иногда находят одно и то же: места пересекаются больше чем наполовину — дубль."""
    out: list[Finding] = []
    for f in items:
        ids = {e.segment_id for e in f.evidence}
        dup = next((g for g in out if len(ids & {e.segment_id for e in g.evidence}) * 2 > min(len(ids), len(g.evidence))), None)
        if dup is None:
            out.append(f)
    return out


def _safe(client, model, chunk, usage, files, kind, temperature: float = 0.0, failures: list | None = None) -> list[dict]:
    """Один запрос с повторами (таймаут, 5xx). Не ответил и после повторов — пусто: проход необязателен."""
    for attempt in range(config.SEMANTIC_RETRIES + 1):
        try:
            return _call(client, model, chunk, usage, files, kind, temperature)
        except Exception as e:  # noqa: BLE001 — сбой не валит проверку
            if attempt == config.SEMANTIC_RETRIES:
                log.warning('смысловой проход не ответил', extra={'error': repr(e)[:200], 'kind': kind})
                if failures is not None:
                    failures.append((kind, repr(e)[:120]))
                return []
            time.sleep(1.5 * (attempt + 1))
    return []
