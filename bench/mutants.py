"""Мутационный тест ревизора (ZAKUP-29): «а на другом ТЗ сработает?».

Берём чистый .docx (внутренне согласованный пакет), подменяем в ОДНОМ файле одно число, единицу
или срок — получаем внедрённую ошибку с известными координатами (файл, раздел, абзац, что на что
заменили). Генерируем 50–100 таких мутантов на разных формулировках (не из «Хеты»), прогоняем каждый
через настоящий конвейер и считаем по каждому типу ошибки: сколько внедрили, сколько нашли (recall),
сколько при этом лишних замечаний (precision) и время на пакет.

    python -m bench.mutants                       # ~60 мутантов, без LLM (правила) — детерминированно
    python -m bench.mutants --count 100 --seed 1
    python -m bench.mutants --llm --model deepseek/deepseek-v4-flash   # через модель

Результат: bench/mutants.json, bench/mutants.md (таблица для слайда Насти и бенчмарка Миши),
bench/mutants.svg (график recall/precision по типам, без сторонних зависимостей).

Чистый пакет генерируется синтетически с РАЗНЫМИ объектами/параметрами/числами именно для того,
чтобы ответ «работает не только на „Хете“» был подкреплён цифрой на новых формулировках.
"""
from __future__ import annotations

import argparse
import json
import logging
import re
import statistics
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

OUT = Path(__file__).parent
TYPES = ('value_mismatch', 'threshold_mismatch', 'unit_mismatch', 'arithmetic')
TYPE_RU = {'value_mismatch': 'Разные значения', 'threshold_mismatch': 'Разные пороги',
           'unit_mismatch': 'Разные единицы срока', 'arithmetic': 'Арифметика состава'}


def _fmt(x: float, dec: int) -> str:
    return f'{x:.{dec}f}'.replace('.', ',')


def _trim(x: float) -> str:
    return f'{x:.2f}'.rstrip('0').rstrip('.').replace('.', ',') or '0'


@dataclass
class Mutation:
    mid: str
    type: str                         # тип внедрённой ошибки (ожидаемый тип замечания)
    file: str                         # в каком файле подменили
    section: str
    para: int                         # индекс абзаца, где подмена
    find: str                         # что заменили
    repl: str                         # на что
    token: str                        # по чему узнаём замечание в цитате (мутированное число/слово)
    clean_text: str
    mutant_text: str
    expected_types: tuple = ()         # какие типы замечаний засчитываем за попадание

    def coords(self) -> str:
        return f'{self.file} · {self.section} · абз. {self.para}: «{self.find}» → «{self.repl}»'


@dataclass
class Base:
    name: str
    files: dict[str, list[tuple[str, str]]]      # имя файла -> [(раздел, текст абзаца)]
    mutations: list[Mutation] = field(default_factory=list)


# ---------- генерация чистых пакетов и мутаций ----------

# У каждого семейства — СВОЙ объект и своя размерность, чтобы требования разных семейств не склеивались
# при группировке. Иначе «гарантийный срок» и «срок гарантийного ремонта» одной котельной солвер принимает
# за один параметр (общие основы «срок»+«гаран», один объект) — ложное замечание уже на чистом пакете.
FLOW_OBJ = ['очистных сооружений', 'насосной станции', 'канализационной насосной станции']
# Каждый параметр длины — со своими реалистичными значениями и шагом мутации (единицы, десятичные — свои)
LEN_PARAM = [
    {'param': 'Высота помещений', 'unit': 'м', 'dec': 2, 'vals': [2.70, 2.75, 3.00, 2.50, 2.80], 'bump': 0.10},
    {'param': 'Толщина утеплителя стен', 'unit': 'мм', 'dec': 0, 'vals': [100, 150, 200, 120, 180], 'bump': 50},
    {'param': 'Высота ограждения территории', 'unit': 'м', 'dec': 2, 'vals': [2.00, 2.20, 1.80, 2.50, 2.10], 'bump': 0.20},
]
REP_OBJ = ['дренажного насоса', 'приточной вентиляционной установки', 'грузового лифта']   # срок ремонта (duration)
GUAR_OBJ = ['модульное здание', 'систему видеонаблюдения', 'комплект мебели']              # гарантийный срок (duration)
ARITH = [(3, 0.1), (2, 0.15), (4, 0.05), (3, 0.2), (2, 0.25)]


def build_one(v: int) -> Base:
    """Один внутренне согласованный пакет из двух файлов: основное ТЗ и приложение.
    Пять семейств требований -> пять мутаций (по одной на тип ошибки, числа зависят от v)."""
    fa, fb = f'Описание объекта закупки (вариант {v}).docx', f'Приложение к ТЗ (вариант {v}).docx'
    a: list[tuple[str, str]] = []
    b: list[tuple[str, str]] = []
    muts: list[Mutation] = []

    def pair(section: str, text: str) -> tuple[int, int]:
        a.append((section, text))
        b.append((section, text))
        return 2 * (len(a) - 1) + 1, 2 * (len(b) - 1) + 1     # абзац текста в A и в B (после заголовка)

    def mut(mid, typ, file, section, para, find, repl, token, clean, expected) -> None:
        muts.append(Mutation(mid=mid, type=typ, file=file, section=section, para=para, find=find, repl=repl,
                             token=token, clean_text=clean, mutant_text=clean.replace(find, repl, 1),
                             expected_types=expected))

    # 1) value_mismatch — расход/производительность, operator '='
    obj = FLOW_OBJ[v % len(FLOW_OBJ)]
    val = [5.0, 7.5, 9.0, 12.0, 6.0][v % 5]
    t = f'Производительность {obj} составляет {_fmt(val, 1)} м3/сут.'
    _, pb = pair('Поставляемое оборудование', t)
    mut(f'v{v}-flow', 'value_mismatch', fb, 'Поставляемое оборудование', pb,
        _fmt(val, 1), _fmt(val * 2, 1), _fmt(val * 2, 1), t, ('value_mismatch',))

    # 2) threshold_mismatch — порог «не менее», длина
    cfg = LEN_PARAM[v % len(LEN_PARAM)]
    dec = cfg['dec']
    h = cfg['vals'][v % len(cfg['vals'])]
    clean_h, bad_h = _fmt(h, dec), _fmt(h + cfg['bump'], dec)
    t = f'{cfg["param"]} должна быть не менее {clean_h} {cfg["unit"]}.'
    _, pb = pair('Строительные решения', t)
    mut(f'v{v}-thr', 'threshold_mismatch', fb, 'Строительные решения', pb,
        f'{clean_h} {cfg["unit"]}', f'{bad_h} {cfg["unit"]}', f'{bad_h} {cfg["unit"]}', t, ('threshold_mismatch',))

    # 3) unit_mismatch — срок ремонта в календарных vs рабочих днях (объект НЕ пересекается с семейством 4)
    dobj = REP_OBJ[v % len(REP_OBJ)]
    days = [20, 30, 14, 45, 15][v % 5]
    t = f'Ремонт {dobj} выполняется в течение {days} календарных дней.'
    _, pb = pair('Гарантийные обязательства', t)
    mut(f'v{v}-unit', 'unit_mismatch', fb, 'Гарантийные обязательства', pb,
        'календарных', 'рабочих', 'рабочих', t, ('unit_mismatch',))

    # 4) value_mismatch — гарантийный срок, точное значение в месяцах
    gobj = GUAR_OBJ[v % len(GUAR_OBJ)]
    mon = [24, 12, 36, 18, 48][v % 5]
    t = f'Гарантийный срок на {gobj} составляет {mon} месяцев.'
    _, pb = pair('Гарантия качества товара', t)
    mut(f'v{v}-guar', 'value_mismatch', fb, 'Гарантия качества товара', pb,
        f'{mon} месяцев', f'{mon + 12} месяцев', f'{mon + 12} месяцев', t, ('value_mismatch',))

    # 5) arithmetic — N котлов «по P МВт» (осн. ТЗ) против суммарной мощности (приложение)
    n, p = ARITH[v % len(ARITH)]
    total = round(n * p, 2)
    bad = round(total + 0.1, 2)
    words = {2: 'два', 3: 'три', 4: 'четыре'}[n]
    ta = f'В составе котельной предусмотреть {n} ({words}) водогрейных котла мощностью {_trim(p)} МВт каждый.'
    tb = f'Суммарная тепловая мощность котельной — не менее {_trim(total)} МВт.'
    a.append(('Тепломеханическое оборудование', ta))
    b.append(('Состав котельной', tb))
    pb = 2 * (len(b) - 1) + 1
    mut(f'v{v}-arith', 'arithmetic', fb, 'Состав котельной', pb,
        f'{_trim(total)} МВт', f'{_trim(bad)} МВт', _trim(bad), tb, ('arithmetic',))

    return Base(name=f'variant-{v}', files={fa: a, fb: b}, mutations=muts)


def build_bases(count: int) -> list[Base]:
    """Столько пакетов, чтобы суммарно получилось не меньше count мутаций."""
    bases, n = [], 0
    v = 0
    while n < count:
        base = build_one(v)
        bases.append(base)
        n += len(base.mutations)
        v += 1
    return bases


# ---------- запись .docx и мутация одного абзаца ----------

def write_docx(path: Path, blocks: list[tuple[str, str]]) -> None:
    from docx import Document
    doc = Document()
    for i, (section, text) in enumerate(blocks, 1):
        title = section if re.match(r'^\d', section) else f'{i}. {section}'
        doc.add_paragraph(title)
        doc.add_paragraph(text)
    doc.save(str(path))


def write_package(base: Base, dir: Path, mutate: Mutation | None = None) -> list[Path]:
    paths = []
    for name, blocks in base.files.items():
        if mutate and name == mutate.file:
            blocks = [(sec, txt.replace(mutate.find, mutate.repl, 1)) if 2 * i + 1 == mutate.para else (sec, txt)
                      for i, (sec, txt) in enumerate(blocks)]
        p = dir / name
        write_docx(p, blocks)
        paths.append(p)
    return paths


# ---------- прогон конвейера и сопоставление ----------

def _key(f) -> tuple:
    return (f.type, frozenset((e.file, re.sub(r'\s+', ' ', e.quote.strip())) for e in f.evidence))


def _hit(f, m: Mutation) -> bool:
    if f.type not in m.expected_types:
        return False
    tok = re.sub(r'\s+', ' ', m.token)
    return any(e.file == m.file and tok in re.sub(r'\s+', ' ', e.quote) for e in f.evidence)


def run_pipeline(paths: list[Path], out: Path, use_llm: bool, model: str | None):
    """Только детерминированные числовые замечания солвера — именно их меряет метрика ZAKUP-29.
    Текстовые разночтения (LLM-судья) и неизмеримые формулировки — отдельные фичи со своим эталоном."""
    from reviser.pipeline import run
    job = run(paths, out, model=model, use_llm=use_llm, norms_online=False, fixes=False, text_conflict=False)
    return [f for f in job.findings if f.type in TYPES]


@dataclass
class Result:
    mid: str
    type: str
    detected: bool
    seconds: float
    fp_types: list[str]
    coords: str


def evaluate(bases: list[Base], use_llm: bool = False, model: str | None = None,
             log=lambda *_: None) -> tuple[list[Result], list[str]]:
    results: list[Result] = []
    warnings: list[str] = []
    with tempfile.TemporaryDirectory(prefix='mutants_') as tmp:
        tmp = Path(tmp)
        for base in bases:
            clean_dir = tmp / f'{base.name}_clean'
            clean_dir.mkdir()
            paths = write_package(base, clean_dir)
            baseline = {_key(f) for f in run_pipeline(paths, clean_dir / 'out', use_llm, model)}
            if baseline:
                warnings.append(f'{base.name}: чистый пакет дал {len(baseline)} замечаний (вычтены как фон)')
            for m in base.mutations:
                d = tmp / f'{base.name}_{m.mid}'
                d.mkdir()
                paths = write_package(base, d, mutate=m)
                t0 = time.perf_counter()
                findings = run_pipeline(paths, d / 'out', use_llm, model)
                sec = time.perf_counter() - t0
                fresh = [f for f in findings if _key(f) not in baseline]
                hit = next((f for f in fresh if _hit(f, m)), None)
                fp = [f.type for f in fresh if f is not hit]
                results.append(Result(m.mid, m.type, hit is not None, sec, fp, m.coords()))
                log(f'  {"НАШЛИ " if hit else "ПРОПУСК"} {m.mid:14s} {m.type:19s} '
                    f'лишних {len(fp)} {sec:.2f}с  {m.coords()}')
    return results, warnings


# ---------- отчёт: таблица, json, svg ----------

def summarize(results: list[Result]) -> dict:
    by_type = {}
    for t in TYPES:
        rs = [r for r in results if r.type == t]
        if not rs:
            continue
        found = sum(r.detected for r in rs)
        fp = sum(ft == t for r in results for ft in r.fp_types)
        by_type[t] = {'injected': len(rs), 'found': found, 'recall': found / len(rs),
                      'fp': fp, 'precision': found / (found + fp) if found + fp else 1.0,
                      'avg_sec': statistics.mean(r.seconds for r in rs)}
    found = sum(r.detected for r in results)
    fp = sum(len(r.fp_types) for r in results)
    overall = {'injected': len(results), 'found': found, 'recall': found / max(1, len(results)),
               'fp': fp, 'precision': found / (found + fp) if found + fp else 1.0,
               'avg_sec': statistics.mean(r.seconds for r in results) if results else 0.0}
    return {'by_type': by_type, 'overall': overall}


def write_md(summary: dict, extractor: str, path: Path) -> str:
    lines = [f'# Мутационный тест (ZAKUP-29): внедрили ошибку → нашли ли?\n',
             f'Экстрактор: **{extractor}**. Внедрено {summary["overall"]["injected"]} ошибок '
             f'в синтетических пакетах с разными формулировками (не «Хета»).\n',
             '| Тип ошибки | Внедрено (Y) | Нашли (X) | Recall | Ложных | Precision | Время/пакет, с |',
             '|---|---|---|---|---|---|---|']
    for t in TYPES:
        s = summary['by_type'].get(t)
        if not s:
            continue
        lines.append(f'| {TYPE_RU[t]} (`{t}`) | {s["injected"]} | {s["found"]} | {s["recall"]:.2f} | '
                     f'{s["fp"]} | {s["precision"]:.2f} | {s["avg_sec"]:.2f} |')
    o = summary['overall']
    lines.append(f'| **Итого** | **{o["injected"]}** | **{o["found"]}** | **{o["recall"]:.2f}** | '
                 f'**{o["fp"]}** | **{o["precision"]:.2f}** | **{o["avg_sec"]:.2f}** |')
    lines.append('')
    for t in TYPES:
        s = summary['by_type'].get(t)
        if s:
            lines.append(f'- {TYPE_RU[t]}: нашли **{s["found"]} из {s["injected"]}** (recall {s["recall"]:.0%}).')
    text = '\n'.join(lines) + '\n'
    path.write_text(text, encoding='utf-8')
    return text


def write_svg(summary: dict, path: Path) -> None:
    """Группированные столбики recall/precision по типам — без сторонних зависимостей."""
    types = [t for t in TYPES if t in summary['by_type']]
    W, H, pad, bh = 720, 80 + 60 * len(types), 220, 18
    rows = []
    y = 60
    for t in types:
        s = summary['by_type'][t]
        for i, (lab, val, col) in enumerate((('recall', s['recall'], '#2563eb'), ('precision', s['precision'], '#16a34a'))):
            yy = y + i * (bh + 4)
            w = int((W - pad - 40) * val)
            rows.append(f'<text x="10" y="{yy + bh - 4}" font-size="12" fill="#111">'
                        f'{TYPE_RU[t] if i == 0 else ""}</text>')
            rows.append(f'<rect x="{pad}" y="{yy}" width="{W - pad - 40}" height="{bh}" fill="#eee"/>')
            rows.append(f'<rect x="{pad}" y="{yy}" width="{w}" height="{bh}" fill="{col}"/>')
            rows.append(f'<text x="{pad + 6}" y="{yy + bh - 4}" font-size="11" fill="#fff">{lab} {val:.2f}</text>')
        y += 60
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" font-family="sans-serif">'
           f'<text x="10" y="28" font-size="16" fill="#111">Мутационный тест: recall / precision по типам ошибок</text>'
           + ''.join(rows) + '</svg>')
    path.write_text(svg, encoding='utf-8')


def main(argv=None) -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description='Мутационный тест ревизора (ZAKUP-29)')
    ap.add_argument('--count', type=int, default=60, help='сколько внедрить ошибок (по умолчанию %(default)s)')
    ap.add_argument('--llm', action='store_true', help='экстрактор — модель (иначе правила, детерминированно)')
    ap.add_argument('--model', default=None, help='модель для --llm')
    ap.add_argument('--out', default=str(OUT), help='куда писать mutants.{json,md,svg}')
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    bases = build_bases(a.count)
    extractor = (a.model or 'модель') if a.llm else 'правила (--no-llm)'
    print(f'Пакетов: {len(bases)}, мутаций: {sum(len(b.mutations) for b in bases)}, экстрактор: {extractor}\n')
    results, warnings = evaluate(bases, use_llm=a.llm, model=a.model, log=print)
    summary = summarize(results)
    out = Path(a.out)
    (out / 'mutants.json').write_text(json.dumps(
        {'extractor': extractor, 'summary': summary, 'mutations': [asdict(r) for r in results]},
        ensure_ascii=False, indent=2), encoding='utf-8')
    text = write_md(summary, extractor, out / 'mutants.md')
    write_svg(summary, out / 'mutants.svg')
    print('\n' + text)
    for w in warnings:
        print('ВНИМАНИЕ:', w)
    print(f'Записано: {out / "mutants.json"}, {out / "mutants.md"}, {out / "mutants.svg"}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
