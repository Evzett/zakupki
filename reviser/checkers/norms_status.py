"""Статус НПА: standartgost.ru (основной), кэш SQLite. Формальные проверки обозначений — без сети.

Сеть нестабильна -> каждый запрос с таймаутом, результат кэшируется; при сбое статус 'not_found'
(«проверить вручную»), а не падение. Перед демо прогреть кэш: python -m reviser norms-warm <пакет>.
Не использовать (блокируют/таймаутят): docs.cntd.ru, rst.gov.ru, internet-law.ru, gostexpert.ru, protect.gost.ru.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import httpx

from .. import config
from ..contracts import Evidence, Finding, NormRef, Segment

UA = {'User-Agent': 'Mozilla/5.0 (reviser hackathon prototype)'}


def _db() -> sqlite3.Connection:
    config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.CACHE_DIR / 'norms.sqlite')
    con.execute('CREATE TABLE IF NOT EXISTS norms (code TEXT PRIMARY KEY, data TEXT, fetched REAL)')
    return con


def _standartgost_url(code: str) -> str:
    return 'https://standartgost.ru/g/' + quote(code.replace(' ', '_'))


def _parse_status(html: str) -> dict:
    """Разбор карточки документа на standartgost.ru.

    Статус берём ТОЛЬКО из полей карточки: «Дата введения | …», «Завершение срока действия | …»,
    «Заменен на | …» рядом с ними. Фразы «Заменен на» в тексте самого стандарта относятся к документам,
    на которые он ссылается, — их игнорируем (иначе СП 53-101-98 ошибочно «заменён на ГОСТ 23118-99»).
    """
    t = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', html, flags=re.S | re.I)
    t = re.sub(r'<[^>]+>', '|', t)
    t = re.sub(r'&nbsp;', ' ', t)
    t = re.sub(r'\s+', ' ', t)
    t = re.sub(r'(\|\s*)+', '|', t)
    out: dict = {'status': 'not_found'}
    title = re.search(r'<title>(.*?)</title>', html, re.S | re.I)
    if title:
        out['title'] = re.sub(r'\s+', ' ', title.group(1)).strip()[:200]
    card = re.search(r'\|Дата введения\|([\d.]+)\|(.{0,600})', t)
    if not card:
        return out
    out['introduced'] = card.group(1)
    tail = card.group(2)
    end = re.search(r'Завершение срока действия\|([\d.]+)', tail)
    rep = re.search(r'Заменен\w* на\|\s*((?:ГОСТ|СП|СНиП|СанПиН)[^|]{2,40})', tail)
    if rep:
        out.update(status='replaced', replaced_by=rep.group(1).strip())
    elif end:
        d, m, y = (int(x) for x in end.group(1).split('.'))
        out.update(status='cancelled' if dt.date(y, m, d) <= dt.date.today() else 'active',
                   note=f'срок действия до {end.group(1)}')
    else:
        out['status'] = 'active'
    return out


def _reachable(client: httpx.Client, timeout: float = 3.0) -> bool:
    """Быстрая проба: есть ли вообще сеть до standartgost.ru. Нет — работаем только из кэша."""
    try:
        client.get('https://standartgost.ru/', timeout=timeout, follow_redirects=True)
        return True
    except Exception:  # noqa: BLE001
        return False


def fetch_status(code: str, client: httpx.Client) -> dict:
    url = _standartgost_url(code)
    try:
        r = client.get(url, timeout=config.NORMS_HTTP_TIMEOUT, follow_redirects=True)
        if r.status_code == 200:
            d = _parse_status(r.text)
            d['source_url'] = url
            return d
        return {'status': 'not_found', 'source_url': url, 'note': f'HTTP {r.status_code}'}
    except Exception as exc:  # noqa: BLE001
        return {'status': 'not_found', 'source_url': url, 'note': f'сеть: {type(exc).__name__}'}


def check_status(norms: list[NormRef], online: bool = True, max_age_days: float = 7) -> list[NormRef]:
    con = _db()
    todo = []
    for n in norms:
        if n.type not in ('GOST', 'GOST_R', 'SP', 'SNIP'):
            continue
        row = con.execute('SELECT data, fetched FROM norms WHERE code=?', (n.code,)).fetchone()
        if row and time.time() - row[1] < max_age_days * 86400:
            formal = n.note
            n.__dict__.update({k: v for k, v in json.loads(row[0]).items() if k in NormRef.model_fields})
            if formal:                       # формальная пометка («без года») важнее ответа сайта «404»
                n.note = formal
        elif online:
            todo.append(n)
    if todo:
        client = httpx.Client(headers=UA)
        if not _reachable(client):           # сети нет — оставляем статусы из кэша/непроверенными, не висим
            client.close()
            con.commit()
            con.close()
            return norms
        deadline = time.time() + config.NORMS_DEADLINE
        ex = ThreadPoolExecutor(4)
        try:
            futs = {ex.submit(fetch_status, n.code, client): n for n in todo}
            for fut, n in futs.items():
                try:
                    d = fut.result(timeout=max(0.0, deadline - time.time()))
                except Exception:            # noqa: BLE001 — таймаут этапа/запроса: НПА остаётся непроверенным
                    continue
                formal = n.note
                n.__dict__.update({k: v for k, v in d.items() if k in NormRef.model_fields})
                if formal:
                    n.note = formal
                if d['status'] != 'not_found' or 'сеть' not in (d.get('note') or ''):
                    con.execute('REPLACE INTO norms VALUES (?, ?, ?)', (n.code, json.dumps(d, ensure_ascii=False), time.time()))
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
            client.close()
        con.commit()
    con.close()
    return norms


def norm_findings(norms: list[NormRef], segments: list[Segment], today: dt.date | None = None) -> list[Finding]:
    """Формальные замечания по обозначениям и статусам."""
    today = today or dt.date.today()
    segs = {s.segment_id: s for s in segments}
    out = []

    def ev(n: NormRef):
        sid = n.mentions[0]
        s = segs.get(sid)
        return Evidence(segment_id=sid, file=s.file if s else '', section=s.section if s else '', quote=n.raw[0] if n.raw else n.code)

    for n in norms:
        year = re.search(r'[.\-](\d{4})$', n.code)
        if n.status in ('cancelled', 'replaced'):
            out.append(Finding(finding_id='', type='norm_status', severity='error',
                               title=f'{n.code}: {"заменён" if n.status == "replaced" else "отменён"}',
                               evidence=[ev(n)], calculation=f'замена: {n.replaced_by}' if n.replaced_by else '',
                               recommendation='Заменить ссылку на действующий документ', source='norm_checker'))
        elif year and int(year.group(1)) > today.year:
            out.append(Finding(finding_id='', type='norm_format', severity='warning', title=f'{n.code}: год редакции в будущем',
                               evidence=[ev(n)], recommendation='Проверить обозначение', source='rules'))
        elif n.note and not (n.note or '').startswith(('HTTP', 'сеть')):
            out.append(Finding(finding_id='', type='norm_format', severity='review', title=f'{n.code}: {n.note}',
                               evidence=[ev(n)], recommendation='Уточнить обозначение и редакцию документа', source='rules'))
    return out
