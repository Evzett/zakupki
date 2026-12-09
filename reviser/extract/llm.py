"""LLM-экстрактор требований через OpenAI-совместимый API (RouterAI, Ollama, vLLM — любой).

LLM только извлекает требования в строгий JSON с цитатой. Ничего не считает и не сравнивает:
это делает детерминированный солвер. Сегменты идут пачками, пачки — параллельно.
"""
from __future__ import annotations

import concurrent.futures as cf
import json
import re
import time
from dataclasses import dataclass, field

from .. import config
from ..contracts import Requirement, Segment

# openai импортируется лениво в make_client: пакет нужен только для похода в API, а extract_requirements
# можно вызвать с уже готовым клиентом (в т. ч. поддельным в тестах) без установленного openai.

SYSTEM = """Ты извлекаешь количественные и сроковые требования из технического задания госзакупки (44-ФЗ).
Верни ТОЛЬКО JSON вида {"requirements": [ ... ]}. Каждый элемент:
{"segment_id": "<id сегмента>", "object": "<к чему относится>", "parameter": "<что ограничено>",
 "operator": "=|>=|<=|>|<|range", "value": <число>, "value_max": <число или null>,
 "unit": "<единица как в тексте>", "multiplier": <целое>, "aggregate": "each|total", "quote": "<точная цитата с числом>"}

Правила:
- «не менее X» -> ">="; «не более X», «в течение X», «не позднее X» (для сроков) -> "<="; «от X до Y» -> "range" (value=X, value_max=Y); иначе "=".
- «3 котла по 0,1 МВт», «3 (три) котла мощностью 0,1 МВт каждый» -> value=0.1, unit="МВт", multiplier=3, aggregate="each".
- «суммарная/общая мощность не менее 0,4 МВт» -> multiplier=1, aggregate="total".
- Десятичную запятую переводи в точку. «минус 50 °С» -> value=-50. Число словами в скобках («14 (четырнадцати)») не дублируй.
- unit пиши как в тексте и сохраняй смысл: «календарных дней» и «рабочих дней» — разные единицы.
- object — конкретное изделие/система/помещение, к которому относится требование (котельная, котёл, ЛОС, модульное здание, помещения, насос), а не действие («гарантийный ремонт» — это parameter). Если изделие не названо в предложении, возьми его из раздела или имени файла («Приложение 3 к ТЗ ЛОС» -> ЛОС, «Котельная» -> котельная). parameter — что ограничено: «срок гарантийного ремонта», «тепловая мощность». Оба — короткие, в именительном падеже.
- НЕ извлекай: номера пунктов, номера и годы НПА (ГОСТ 9.402-2004), даты, телефоны, кадастровые номера, адреса.
- Если в сегменте нет требований — не пиши для него ничего. Не придумывай значений, которых нет в тексте."""


@dataclass
class LLMStats:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0
    errors: list[str] = field(default_factory=list)
    invalid_json: int = 0
    cost: float = 0.0              # из usage.cost (RouterAI отдаёт стоимость запроса)
    timed_out: bool = False        # этап упёрся в дедлайн — часть пачек не ответила
    fallback_ids: list[str] = field(default_factory=list)  # сегменты, которые надо добрать правилами


def make_client() -> 'OpenAI':
    if not config.LLM_API_KEY:
        raise RuntimeError('Нет ROUTERAI_API_KEY в .env')
    from openai import OpenAI
    return OpenAI(base_url=config.LLM_BASE_URL, api_key=config.LLM_API_KEY,
                  timeout=config.LLM_CALL_TIMEOUT, max_retries=config.LLM_RETRIES)


def _parse_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r'\{.*\}', text, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


def _user_prompt(batch: list[Segment]) -> str:
    lines = [f'[{s.segment_id}] (файл: {s.file}; раздел: {s.section[:80]}) {s.text}' for s in batch]
    return 'Сегменты ТЗ:\n' + '\n'.join(lines)


def extract_batch(client: OpenAI, model: str, batch: list[Segment], stats: LLMStats,
                  json_mode: bool = True) -> tuple[list[Requirement], bool]:
    """Вернуть (требования, ответил_ли). ok=False — сбой API или так и не вернулся валидный JSON."""
    msgs = [{'role': 'system', 'content': SYSTEM}, {'role': 'user', 'content': _user_prompt(batch)}]
    kw = {'response_format': {'type': 'json_object'}} if json_mode else {}
    t0 = time.perf_counter()
    for attempt in range(2):
        try:
            r = client.chat.completions.create(model=model, messages=msgs, temperature=0, max_tokens=4000, **kw)
        except Exception as exc:  # noqa: BLE001
            if json_mode and attempt == 0 and 'response_format' in str(exc).lower():
                kw = {}
                continue
            stats.errors.append(f'{type(exc).__name__}: {str(exc)[:200]}')
            return [], False
        stats.calls += 1
        if r.usage:
            stats.prompt_tokens += r.usage.prompt_tokens or 0
            stats.completion_tokens += r.usage.completion_tokens or 0
            stats.cost += float(getattr(r.usage, 'cost', 0) or 0)
        content = r.choices[0].message.content or ''
        try:
            data = _parse_json(content)
            out = []
            ids = {s.segment_id for s in batch}
            for item in data.get('requirements', []):
                try:
                    req = Requirement.model_validate(item)
                except Exception:  # noqa: BLE001 — одна кривая запись не валит пачку
                    continue
                if req.segment_id not in ids and len(batch) == 1:
                    req.segment_id = batch[0].segment_id
                out.append(req)
            stats.seconds += time.perf_counter() - t0
            return out, True
        except Exception:  # noqa: BLE001
            stats.invalid_json += 1
            msgs = msgs + [{'role': 'assistant', 'content': content[:2000]},
                           {'role': 'user', 'content': 'Ответ не является корректным JSON. Верни только JSON {"requirements": [...]}.'}]
    stats.seconds += time.perf_counter() - t0
    return [], False


def extract_requirements(segments: list[Segment], model: str | None = None, batch_size: int | None = None,
                         concurrency: int | None = None, client: OpenAI | None = None,
                         deadline: float | None = None) -> tuple[list[Requirement], LLMStats]:
    """Извлечь требования пачками параллельно. Весь этап ограничен дедлайном (config.EXTRACT_DEADLINE):
    пачки, не ответившие в срок или со сбоем, помечаются в stats.fallback_ids — их добирает пайплайн
    экстрактором на правилах, чтобы демо не висело из-за одного медленного ответа LLM."""
    model = model or config.LLM_MODEL
    batch_size = batch_size or config.LLM_BATCH
    client = client or make_client()
    stats = LLMStats()
    batches = [segments[i:i + batch_size] for i in range(0, len(segments), batch_size)]
    deadline_ts = time.perf_counter() + (deadline if deadline is not None else config.EXTRACT_DEADLINE)
    reqs: list[Requirement] = []
    wall = time.perf_counter()
    ex = cf.ThreadPoolExecutor(max_workers=concurrency or config.LLM_CONCURRENCY)
    try:
        futs = {ex.submit(extract_batch, client, model, b, stats): b for b in batches}
        for fut, batch in futs.items():
            remaining = deadline_ts - time.perf_counter()
            try:
                res, ok = fut.result(timeout=max(0.0, remaining))
                reqs.extend(res)
                if not ok:
                    stats.fallback_ids.extend(s.segment_id for s in batch)
            except cf.TimeoutError:
                stats.timed_out = True
                stats.fallback_ids.extend(s.segment_id for s in batch)
    finally:
        ex.shutdown(wait=False, cancel_futures=True)   # не ждём зависшие пачки: у вызова свой таймаут
    stats.seconds = time.perf_counter() - wall
    by_id = {s.segment_id: s for s in segments}
    for i, r in enumerate(reqs):
        r.req_id = f'r{i}'
        if r.segment_id not in by_id:                       # модель перепутала id — ищем сегмент по цитате
            seg = next((s for s in segments if r.quote and r.quote[:30] in s.text), None)
            if seg:
                r.segment_id = seg.segment_id
    return reqs, stats
