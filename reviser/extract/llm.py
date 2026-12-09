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

from openai import OpenAI

from .. import config
from ..contracts import Requirement, Segment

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


def make_client() -> OpenAI:
    if not config.LLM_API_KEY:
        raise RuntimeError('Нет ROUTERAI_API_KEY в .env')
    return OpenAI(base_url=config.LLM_BASE_URL, api_key=config.LLM_API_KEY, timeout=120, max_retries=2)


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
                  json_mode: bool = True) -> list[Requirement]:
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
            return []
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
            return out
        except Exception:  # noqa: BLE001
            stats.invalid_json += 1
            msgs = msgs + [{'role': 'assistant', 'content': content[:2000]},
                           {'role': 'user', 'content': 'Ответ не является корректным JSON. Верни только JSON {"requirements": [...]}.'}]
    stats.seconds += time.perf_counter() - t0
    return []


def extract_requirements(segments: list[Segment], model: str | None = None, batch_size: int | None = None,
                         concurrency: int | None = None, client: OpenAI | None = None) -> tuple[list[Requirement], LLMStats]:
    model = model or config.LLM_MODEL
    batch_size = batch_size or config.LLM_BATCH
    client = client or make_client()
    stats = LLMStats()
    batches = [segments[i:i + batch_size] for i in range(0, len(segments), batch_size)]
    reqs: list[Requirement] = []
    wall = time.perf_counter()
    with cf.ThreadPoolExecutor(max_workers=concurrency or config.LLM_CONCURRENCY) as ex:
        for res in ex.map(lambda b: extract_batch(client, model, b, stats), batches):
            reqs.extend(res)
    stats.seconds = time.perf_counter() - wall
    by_id = {s.segment_id: s for s in segments}
    for i, r in enumerate(reqs):
        r.req_id = f'r{i}'
        if r.segment_id not in by_id:                       # модель перепутала id — ищем сегмент по цитате
            seg = next((s for s in segments if r.quote and r.quote[:30] in s.text), None)
            if seg:
                r.segment_id = seg.segment_id
    return reqs, stats
