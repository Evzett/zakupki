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
