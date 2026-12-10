"""Единый JSON-контракт между этапами: Segment -> Requirement / NormRef -> Finding -> JobResult.

Источник правды для бэка, ML и фронта. JSON Schema для LLM и TS-типы генерируются отсюда:
    python -m reviser.contracts > contracts.schema.json
"""
from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field


class Loc(BaseModel):
    """Где в файле лежит текст. Нужен, чтобы повесить комментарий Word на нужный абзац."""
    kind: Literal['para', 'table', 'pdf', 'text'] = 'para'
    para: int | None = None          # индекс абзаца в теле документа (kind=para)
    table: int | None = None         # индекс таблицы (kind=table)
    row: int | None = None
    col: int | None = None
    cell_para: int | None = None     # индекс абзаца внутри ячейки
    page: int | None = None          # для PDF


class Segment(BaseModel):
    segment_id: str
    file: str
    section: str = ''                # левая ячейка строки таблицы или ближайший заголовок
    loc: Loc
    text: str                        # дословно — его цитируем в замечаниях и комментариях Word
    norm: str = ''                   # для поиска и сравнения: «20 (двадцати) дней» -> «20 дней», латинские
                                     # буквы-двойники -> кириллица, «м³» -> «м3»; см. reviser/normalize.py


class FileStatus(BaseModel):
    name: str
    status: Literal['parsed', 'converted', 'skipped_graphic', 'failed']
    segments: int = 0
    note: str = ''


Operator = Literal['=', '>=', '<=', '>', '<', 'range']
Aggregate = Literal['each', 'total']


class Requirement(BaseModel):
    """Количественное или сроковое требование. LLM ТОЛЬКО извлекает, ничего не считает."""
    req_id: str = ''
    segment_id: str = ''
    object: str = Field(description='к чему относится: котёл, котельная, ЛОС, помещения, гарантийный ремонт…')
    parameter: str = Field(description='что ограничено: мощность, производительность, высота, срок…')
    operator: Operator = '='
    value: float
    value_max: float | None = Field(None, description='верхняя граница для operator=range')
    unit: str = Field(description='единица как в тексте: МВт, кВт, м3/сут, м, мм, календарных дней, рабочих дней, лет…')
    multiplier: int = Field(1, description='сколько штук объектов, если указано «3 котла по …»')
    aggregate: Aggregate = Field('each', description='each — на единицу, total — суммарно на все')
    quote: str = Field(description='точная цитата из сегмента, где стоит число')


class NormRef(BaseModel):
    code: str                        # нормализованное обозначение: «ГОСТ Р 58760-2024»
    type: str                        # GOST | GOST_R | SP | SNIP | SANPIN | SO | PUE | FZ | PP | PRIKAZ
    mentions: list[str] = []         # segment_id всех мест
    raw: list[str] = []              # как написано в тексте
    status: Literal['active', 'cancelled', 'replaced', 'not_found', 'unchecked'] = 'unchecked'
    replaced_by: str | None = None
    title: str | None = None
    source_url: str | None = None
    note: str | None = None


class Evidence(BaseModel):
    segment_id: str
    file: str
    section: str = ''
    quote: str


FindingType = Literal['arithmetic', 'value_mismatch', 'threshold_mismatch', 'unit_mismatch',
                      'norm_status', 'norm_format', 'norm_value', 'text_conflict', 'broken_xref',
                      'vague_requirement', 'missing_info']


class Fix(BaseModel):
    """Готовая правка к замечанию (фича 19): замена в одном фрагменте, перепроверенная солвером."""
    group: str = Field('', description='набор правок, которые проверены вместе (связанные замечания правим разом)')
    file: str
    segment_id: str
    old: str = Field(description='дословный фрагмент текста документа, который заменяем')
    new: str = Field(description='на что заменить')
    why: str = ''
    verified: bool = Field(False, description='солвер заново извлёк требования из правленого текста: противоречие ушло, новых нет')
    check_note: str = ''
    source: Literal['llm', 'rules'] = 'llm'


class Finding(BaseModel):
    finding_id: str
    type: FindingType
    severity: Literal['error', 'warning', 'review']
    title: str
    evidence: list[Evidence]
    calculation: str = ''
    recommendation: str = ''
    source: Literal['solver', 'norm_checker', 'llm_judge', 'rules'] = 'solver'
    fixes: list[Fix] = []


class JobResult(BaseModel):
    job_id: str
    stage: Literal['ingest', 'extract', 'check', 'report', 'done', 'failed'] = 'done'
    files: list[FileStatus] = []
    findings: list[Finding] = []
    norms: list[NormRef] = []
    requirements: list[Requirement] = []
    stats: dict = {}
    downloads: dict = {}


class ExtractionOutput(BaseModel):
    """То, что возвращает LLM на пачку сегментов."""
    requirements: list[Requirement]


if __name__ == '__main__':
    print(json.dumps({m.__name__: m.model_json_schema() for m in (Segment, Requirement, NormRef, Finding, JobResult)},
                     ensure_ascii=False, indent=2))
