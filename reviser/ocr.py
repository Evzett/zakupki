"""Распознавание сканов: графический PDF и DOCX из картинок -> текст через модель с распознаванием изображений.

Gemma 4 читает картинки и в облаке (RouterAI), и локально (Ollama), поэтому один путь подходит и прототипу,
и закрытому контуру. Страницы рендерятся PyMuPDF; текст режется на абзацы и становится обычными сегментами —
дальше их проверяют те же правила и модель, что и текст из DOCX.
Без ключа модели (или REVISER_NO_LLM) файл остаётся skipped_graphic, как раньше.
"""
from __future__ import annotations

import base64
import logging
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config
from .contracts import FileStatus, Loc, Segment
from .normalize import normalize

log = logging.getLogger('reviser.ocr')

PROMPT = ('Распознай весь текст на изображении дословно, сохраняя порядок строк. '
          'Каждый пункт или абзац — с новой строки, между абзацами пустая строка. '
          'Таблицы — по строке на строку таблицы, ячейки через « | ». '
          'Ничего не добавляй, не пересказывай и не исправляй. Если текста нет — ответь пустой строкой.')


def available() -> bool:
    return bool(config.LLM_API_KEY or 'localhost' in (config.LLM_BASE_URL or '')) and not config.LLM_DISABLED


def _pdf_pages(path: Path) -> list[bytes]:
    import fitz
    with fitz.open(path) as doc:
        return [doc[i].get_pixmap(dpi=config.OCR_DPI).tobytes('png') for i in range(min(len(doc), config.OCR_MAX_PAGES))]


def _docx_images(path: Path) -> list[bytes]:
    with zipfile.ZipFile(path) as z:
        names = sorted(n for n in z.namelist()
                       if n.startswith('word/media/') and n.lower().endswith(('.png', '.jpg', '.jpeg')))
        return [z.read(n) for n in names[:config.OCR_MAX_PAGES]]


def _read_image(client, model: str, img: bytes, usage: dict) -> str:
    mime = 'image/png' if img[:4] == b'\x89PNG' else 'image/jpeg'
    r = client.chat.completions.create(
        model=model, temperature=0, max_tokens=4000, timeout=config.OCR_CALL_TIMEOUT,
        messages=[{'role': 'user', 'content': [
            {'type': 'text', 'text': PROMPT},
            {'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,' + base64.b64encode(img).decode()}}]}])
    if r.usage:
        usage['cost'] = usage.get('cost', 0.0) + float(getattr(r.usage, 'cost', 0) or 0)
    if not r.choices:
        raise RuntimeError(f'модель {model} не вернула ответ на картинку')
    return (r.choices[0].message.content or '').strip()


def _blocks(text: str) -> list[str]:
    parts = re.split(r'\n\s*\n', text)
    out = []
    for p in parts:
        p = re.sub(r'[ \t]+', ' ', p.replace('\n', ' ')).strip()
        if len(p) >= 3:
            out.append(p)
    return out


def ocr_file(path: Path, model: str | None = None, usage: dict | None = None) -> list[Segment]:
    from .extract.llm import make_client
    usage = usage if usage is not None else {}
    images = _pdf_pages(path) if path.suffix.lower() == '.pdf' else _docx_images(path)
    if not images:
        return []
    client = make_client()
    # картинки — модели с распознаванием изображений (ZAKUP-120: REVISER_VISION_MODEL); текстовая deepseek
    # на картинке отвечает пустым ответом (ZAKUP-125: план школы не распознавался)
    model = model or config.OCR_MODEL or config.VISION_MODEL or config.LLM_MODEL
    with ThreadPoolExecutor(min(4, len(images))) as ex:
        texts = list(ex.map(lambda im: _read_image(client, model, im, usage), images))
    segs = []
    for pno, text in enumerate(texts):
        for b_i, block in enumerate(_blocks(text)):
            segs.append(Segment(segment_id=f'{path.name}#ocr{pno}b{b_i}', file=path.name,
                                loc=Loc(kind='pdf', page=pno, para=b_i), text=block, norm=normalize(block)))
    return segs


def ocr_scans(paths: list[Path], statuses: list[FileStatus], model: str | None = None) -> tuple[list[Segment], dict]:
    """Распознать все файлы со статусом skipped_graphic. Статус меняется на converted с пометкой OCR."""
    by_name = {Path(p).name: Path(p) for p in paths}
    usage: dict = {'files': 0, 'cost': 0.0}
    segs: list[Segment] = []
    if not available():
        return segs, usage
    for st in statuses:
        p = by_name.get(st.name)
        if st.status != 'skipped_graphic' or not p or p.suffix.lower() not in ('.pdf', '.docx'):
            continue
        try:
            s = ocr_file(p, model, usage)
        except Exception as e:  # noqa: BLE001 — сбой распознавания не валит проверку: файл остаётся сканом
            log.warning('распознавание не удалось', extra={'file': p.name, 'error': repr(e)[:200]})
            st.note += ' · распознать не удалось'
            continue
        if s:
            segs += s
            usage['files'] += 1
            st.status, st.segments = 'converted', len(s)
            st.note = 'скан распознан моделью (OCR): проверьте цитаты по оригиналу'
    return segs, usage
