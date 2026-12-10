"""Общие тексты для Word и API (ТЗ на бэкенд, 4.4): Word-комментарий и карточка на экране пишут одинаково.

Справочник обоснований — data/sources.json (Серёжа, ZAKUP-60/70): статья 44-ФЗ, КоАП, решения ФАС по типу замечания.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from .contracts import Finding, NormRef, Segment

SOURCES_PATH = Path(__file__).resolve().parents[1] / 'data' / 'sources.json'

TYPE_RU = {'arithmetic': 'Арифметика', 'value_mismatch': 'Разные значения', 'threshold_mismatch': 'Разные пороги',
           'unit_mismatch': 'Разные единицы', 'norm_status': 'Статус НПА', 'norm_format': 'Обозначение НПА',
           'norm_value': 'Норма ГОСТ/СП', 'text_conflict': 'Текстовое разночтение',
           'broken_xref': 'Битая ссылка', 'vague_requirement': 'Неизмеримая формулировка',
           'missing_info': 'Не хватает сведений'}
SEV_RU = {'error': 'ошибка', 'warning': 'предупреждение', 'review': 'на проверку'}
SEV_CARD = {'error': 'Ошибка', 'warning': 'Предупреждение', 'review': 'Нужно проверить'}

# Что за проблема — вторая половина «Ошибка · противоречие между файлами»
KIND_RU = {'arithmetic': 'не сходится с составом', 'value_mismatch': 'противоречие между файлами',
           'threshold_mismatch': 'разные пороги в файлах', 'unit_mismatch': 'разные единицы срока',
           'norm_status': 'устаревший НПА', 'norm_format': 'неточное обозначение НПА',
           'norm_value': 'расходится с нормой', 'text_conflict': 'текстовое разночтение',
           'broken_xref': 'битая ссылка внутри пакета', 'vague_requirement': 'неизмеримая формулировка',
           'missing_info': 'не хватает обязательных сведений'}

# Заголовок карточки простым языком; {p} — параметр из исходного заголовка солвера
TITLE_RU = {'arithmetic': 'Сумма по составу не сходится с итогом: {p}',
            'value_mismatch': 'В файлах разные значения: {p}',
            'threshold_mismatch': 'В файлах разные пороги: {p}',
            'unit_mismatch': 'Срок указан в разных днях: {p}',
            'norm_status': 'Ссылка на недействующий документ: {p}',
            'norm_format': 'Обозначение документа записано неточно: {p}',
            'norm_value': 'Значение расходится с нормой: {p}',
            'text_conflict': 'Разночтение в тексте: {p}',
            'broken_xref': 'Ссылка ведёт в никуда: {p}',
            'vague_requirement': 'Требование нельзя проверить: {p}',
            'missing_info': 'Не указано: {p}'}

_POINT = re.compile(r'^\s*(\d{1,2}(?:\.\d{1,3}){0,4})\.?\s+(?=\S)')


def card_title(f: Finding) -> str:
    if f.source == 'llm_judge':          # смысловой проход: модель уже пишет заголовок простым языком
        return f.title
    if f.type.startswith('norm_') or f.type == 'broken_xref':
        tail = f.title                  # «СП 53-101-98: отменён» — обозначение документа нужно целиком
    else:
        tail = f.title.split(':', 1)[1].strip() if ':' in f.title else f.title
    tpl = TITLE_RU.get(f.type)
    return tpl.format(p=tail) if tpl and tail else f.title


def kind_ru(f: Finding) -> str:
    return f'{SEV_CARD[f.severity]} · {KIND_RU.get(f.type, TYPE_RU.get(f.type, f.type))}'


def short_file(name: str) -> str:
    """«Приложение 2 к ТЗ Котельная Хета.doc» -> «Прил. 2 Котельная Хета»."""
    s = Path(name).stem
    s = re.sub(r'^Приложение\s*', 'Прил. ', s, flags=re.I)
    s = re.sub(r'\s+к\s+(ТЗ|техническому заданию)\s*', ' ', s, flags=re.I)
    return re.sub(r'\s{2,}', ' ', s).strip()


def where(seg: Segment | None, section: str = '') -> str:
    """Номер пункта, если абзац с него начинается («3.5. …» -> «п. 3.5»), иначе раздел, иначе страница PDF."""
    if seg is not None:
        m = _POINT.match(seg.text)
        if m and '.' in m.group(1):
            return f'п. {m.group(1)}'
        section = section or seg.section
        m = re.fullmatch(r'\s*(\d{1,2}(?:\.\d{1,3}){0,4})\.?\s*', section)
        if m:
            return f'разд. {m.group(1)}' if '.' not in m.group(1) else f'п. {m.group(1)}'
        if not section and seg.loc.kind == 'pdf' and seg.loc.page is not None:
            return f'стр. {seg.loc.page + 1}'
    return section[:80] if section else ''


@lru_cache(maxsize=1)
def _sources() -> dict:
    try:
        return json.loads(SOURCES_PATH.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _norm_files(n: NormRef) -> set[str]:
    return {m.split('#', 1)[0] for m in n.mentions if '#' in m}


def sources(f: Finding, norms: list[NormRef] | None = None) -> list[dict]:
    """Ссылки карточки: нормы из самого документа, статья 44-ФЗ, КоАП и типовая практика ФАС."""
    out: list[dict] = []
    seen_norms: set[str] = set()
    if norms:
        ev = {e.segment_id for e in f.evidence}
        ev_files = {e.file for e in f.evidence}
        if f.type in ('norm_status', 'norm_format', 'norm_value'):
            for n in norms:
                if n.source_url and ev & set(n.mentions) and (n.code in f.title or n.status in ('cancelled', 'replaced')):
                    out.append({'kind': 'norm', 'title': n.code, 'url': n.source_url, 'summary': 'из текста документа'})
                    seen_norms.add(n.code)
        elif f.type == 'vague_requirement':
            # Для размытых требований подтягиваем действующие нормы из того же фрагмента / файла документа
            for n in norms:
                if n.code in seen_norms or n.status in ('cancelled', 'replaced'):
                    continue
                if ev & set(n.mentions):
                    out.append({'kind': 'norm', 'title': n.code, 'url': n.source_url or '',
                                'summary': 'упомянуто в этом фрагменте документа'})
                    seen_norms.add(n.code)
                    if len(seen_norms) >= 3:
                        break
            if len(seen_norms) < 3:
                for n in norms:
                    if n.code in seen_norms or n.status in ('cancelled', 'replaced'):
                        continue
                    if ev_files & _norm_files(n):
                        out.append({'kind': 'norm', 'title': n.code, 'url': n.source_url or '',
                                    'summary': 'действующая норма из этого файла — можно сослаться'})
                        seen_norms.add(n.code)
                        if len(seen_norms) >= 3:
                            break
    src = _sources().get(f.type) or {}
    if src.get('law'):
        out.append({'kind': 'law', 'title': src['law'], 'url': src.get('law_url')})
    if src.get('koap'):
        out.append({'kind': 'koap', 'title': src['koap'], 'url': src.get('koap_url')})
    for c in src.get('cases', [])[:2]:
        out.append({'kind': 'fas', 'title': c.get('title', ''), 'url': c.get('url'),
                    'summary': c.get('summary', ''), 'typical': True})
    return out


def risk(f: Finding) -> str:
    return (_sources().get(f.type) or {}).get('risk', '')


def sources_text(f: Finding, norms: list[NormRef] | None = None) -> str:
    """Строка «Основание: …» для комментария Word (только релевантные документу нормы и статья закона)."""
    items = sources(f, norms)
    law = [s for s in items if s['kind'] in ('law', 'norm') and s.get('url')]
    if not law:
        law = [s for s in items if s['kind'] in ('law', 'norm')]
    parts = [f'{s["title"]} ({s["url"]})' if s.get('url') else s['title'] for s in law[:3]]
    return 'Основание: ' + '; '.join(parts) if parts else ''
