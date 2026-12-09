"""Разбор HTML страниц ЕИС: результаты расширенного поиска и вкладка «Документы» извещения.

Чистые функции без сети, чтобы проверять их на сохранённых страницах.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

_TAG = re.compile(r'<[^>]+>')


def _clean(s: str) -> str:
    return re.sub(r'\s+', ' ', html.unescape(_TAG.sub(' ', s))).strip()


def _after(block: str, title: str) -> str:
    """Значение поля «Заказчик», «Объект закупки» и т. п. в карточке результата поиска."""
    m = re.search(re.escape(title) + r'\s*</div>\s*<div[^>]*class="[^"]*registry-entry__body-(?:value|href)[^"]*"[^>]*>(.*?)</div>',
                  block, re.S)
    return _clean(m.group(1)) if m else ''


def _price(s: str) -> float | None:
    s = s.replace('\xa0', '').replace(' ', '').replace('₽', '').replace(',', '.')
    try:
        return float(s)
    except ValueError:
        return None


@dataclass
class Notice:
    reg_number: str
    url: str                       # страница «Общая информация»
    method: str = ''               # «44-ФЗ Электронный аукцион»
    stage: str = ''                # «Подача заявок», «Определение поставщика завершено»…
    object: str = ''
    customer: str = ''
    customer_url: str = ''
    price: float | None = None
    published: str = ''            # ДД.ММ.ГГГГ
    updated: str = ''
    extra: dict = field(default_factory=dict)


def parse_search(page: str) -> list[Notice]:
    out: list[Notice] = []
    blocks = re.split(r'<div[^>]*class="[^"]*search-registry-entry-block', page)[1:]
    for b in blocks:
        m = re.search(r'href="([^"]*/epz/order/notice/[^"]*regNumber=(\d{11,19}))"', b)
        if not m:
            continue
        url = html.unescape(m.group(1))
        n = Notice(reg_number=m.group(2), url=url if url.startswith('http') else 'https://zakupki.gov.ru' + url)
        if t := re.search(r'registry-entry__header-top__title[^"]*"[^>]*>(.*?)</div>', b, re.S):
            n.method = _clean(t.group(1))
        if t := re.search(r'registry-entry__header-mid__title[^"]*"[^>]*>(.*?)</div>', b, re.S):
            n.stage = _clean(t.group(1))
        n.object = _after(b, 'Объект закупки')
        n.customer = _after(b, 'Заказчик') or _after(b, 'Организация, осуществляющая размещение')
        if t := re.search(r'href="([^"]*/epz/organization/view/[^"]*)"', b):
            n.customer_url = html.unescape(t.group(1))
        if t := re.search(r'price-block__value[^"]*"[^>]*>(.*?)</div>', b, re.S):
            n.price = _price(_clean(t.group(1)))
        for title, val in re.findall(r'data-block__title[^"]*"[^>]*>(.*?)</div>\s*<div[^>]*data-block__value[^"]*"[^>]*>(.*?)</div>',
                                     b, re.S):
            title, val = _clean(title), _clean(val)
            if title.startswith('Размещено'):
                n.published = val
            elif title.startswith('Обновлено'):
                n.updated = val
            elif title:
                n.extra[title] = val
        out.append(n)
    return out


def documents_url(common_info_url: str) -> str:
    """…/notice/ea20/view/common-info.html?regNumber=… → …/documents.html?regNumber=…"""
    return re.sub(r'/[a-z-]+\.html', '/documents.html', common_info_url, count=1)


_FILE = re.compile(r'<a\b([^>]*href="([^"]*/filestore/public/[^"]*uid=[0-9A-Za-z]+[^"]*)"[^>]*)>(.*?)</a>', re.S)


def parse_documents(page: str) -> list[dict]:
    """Ссылки на файлы извещения: [{url, uid, name}] без повторов. Имя — из title или текста ссылки."""
    seen, out = set(), []
    for attrs, url, text in _FILE.findall(page):
        url = html.unescape(url)
        uid = re.search(r'uid=([0-9A-Za-z]+)', url).group(1)
        if uid in seen:
            continue
        seen.add(uid)
        t = re.search(r'title="([^"]*)"', attrs)
        name = _clean(t.group(1)) if t and t.group(1).strip() else _clean(text)
        out.append({'url': url if url.startswith('http') else 'https://zakupki.gov.ru' + url, 'uid': uid, 'name': name})
    return out


def total_pages(page: str) -> int | None:
    nums = [int(x) for x in re.findall(r'data-pagenumber="(\d+)"', page)]
    return max(nums) if nums else None


# --- XML-извещения 44-ФЗ (FTP открытых данных ЕИС, архивы notification_*.xml.zip) ---------------------------
# Схемы менялись (fcsNotificationEA44 → epNotificationEF2020 …), поэтому ищем элементы по локальному имени,
# без привязки к пространству имён и пути.

def _local(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


def _first(root, *names: str) -> str:
    want = set(names)
    for el in root.iter():
        if _local(el.tag) in want and el.text and el.text.strip():
            return el.text.strip()
    return ''


def _date_ru(s: str) -> str:
    """2026-12-01T10:00:00+07:00 → 01.12.2026 (как в карточке поиска)."""
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})', s)
    return f'{m.group(3)}.{m.group(2)}.{m.group(1)}' if m else s


def parse_notice_xml(data: bytes) -> tuple[Notice | None, list[dict]]:
    """Извещение из XML → (Notice, [{uid, name, url}]). Не извещение (протокол, отмена без номера) → (None, [])."""
    import xml.etree.ElementTree as ET
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return None, []
    reg = _first(root, 'purchaseNumber')
    if not re.fullmatch(r'\d{11,19}', reg):
        return None, []
    href = _first(root, 'href')
    n = Notice(reg_number=reg, url=href or f'https://zakupki.gov.ru/epz/order/notice/ea20/view/common-info.html?regNumber={reg}')
    n.object = _first(root, 'purchaseObjectInfo')
    for el in root.iter():
        if _local(el.tag) in ('placingWay', 'placingWayInfo'):
            n.method = '44-ФЗ ' + _first(el, 'name')
            break
    for el in root.iter():
        if _local(el.tag) in ('responsibleOrg', 'responsibleOrgInfo', 'customer'):
            n.customer = _first(el, 'fullName')
            break
    price = _first(root, 'maxPrice')
    try:
        n.price = float(price) if price else None
    except ValueError:
        n.price = None
    n.published = _date_ru(_first(root, 'docPublishDate', 'publishDTInEIS', 'plannedPublishDate'))
    okpd = sorted({el.text.strip() for el in root.iter()
                   if _local(el.tag) in ('OKPDCode', 'code') and el.text and re.fullmatch(r'\d{2}(\.\d+)+', el.text.strip())})
    if okpd:
        n.extra['ОКПД2'] = ', '.join(okpd)
    files, seen = [], set()
    for el in root.iter():
        if _local(el.tag) not in ('attachment', 'attachmentInfo'):
            continue
        url = _first(el, 'url')
        if not url:
            continue
        uid = _first(el, 'publishedContentId') or (re.search(r'uid=([0-9A-Za-z]+)', url) or [None, url[-32:]])[1]
        if uid in seen:
            continue
        seen.add(uid)
        files.append({'uid': uid, 'name': _first(el, 'fileName'), 'url': html.unescape(url)})
    return n, files
