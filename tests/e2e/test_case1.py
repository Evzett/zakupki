"""Сквозной тест по эталону data/gold/case1.json (ZAKUP-28).

Пакет → POST /api/jobs → GET /api/jobs/{id} → в JobResult.findings есть все обязательные ошибки эталона.

- test_gold_*            — эталон корректен и согласован с солвером (без сети и LLM, всегда зелёные);
- test_synthetic_package — пакет из цитат эталона (.docx) через API: запускается всегда, в том числе в CI;
- test_case1_package     — настоящий пакет «Хета» через API; пропускается, если пакета нет.

Пакет ищется в E2E_PACKAGE_DIR, REVISER_DEMO_DIR, data/demo/. Экстрактор: LLM, если в окружении есть
ROUTERAI_API_KEY и не задан E2E_NO_LLM=1, иначе правила (--no-llm). Отчёт по всем ошибкам эталона,
включая необязательные, печатается всегда: python -m pytest -s tests/e2e
"""
from __future__ import annotations

import itertools
import json
import math
import os
import re
import time
from pathlib import Path
from typing import get_args

import pytest
from docx import Document

from reviser.checkers.solver import check
from reviser.contracts import Finding, FindingType, Loc, Requirement, Segment

ROOT = Path(__file__).resolve().parents[2]
GOLD = json.loads((ROOT / 'data' / 'gold' / 'case1.json').read_text(encoding='utf-8'))
ERRORS = GOLD['errors']
REQUIRED = [e for e in ERRORS if e['required']]
TIMEOUT = float(os.environ.get('E2E_TIMEOUT', 900))
NUM = re.compile(r'\d+(?:[.,]\d+)?')


# ---------- сопоставление замечаний с эталоном ----------

def numbers(text: str) -> list[float]:
    return [float(x.replace(',', '.')) for x in NUM.findall(text.replace(' ', ' '))]


def side_ok(side: dict, ev) -> bool:
    if side.get('file') and not re.search(side['file'], ev.file, re.I):
        return False
    if side.get('text') and not re.search(side['text'], ev.quote, re.I):
        return False
    if side.get('values'):
        got = numbers(ev.quote)
        if not any(math.isclose(v, n, rel_tol=1e-6) for v in side['values'] for n in got):
            return False
    return True


def matches(err: dict, f: Finding) -> bool:
    m = err['match']
    if f.type not in m['types']:
        return False
    if m.get('title') and not re.search(m['title'], f.title, re.I):
        return False
    sides = m.get('sides', [])
    if len(f.evidence) < len(sides):
        return False
    return not sides or any(all(side_ok(s, e) for s, e in zip(sides, perm))
                            for perm in itertools.permutations(f.evidence, len(sides)))


def score(findings: list[Finding], errors: list[dict] = ERRORS) -> dict[str, Finding | None]:
    return {e['id']: next((f for f in findings if matches(e, f)), None) for e in errors}


def report(found: dict[str, Finding | None], findings: list[Finding], extractor: str) -> str:
    lines = [f'Эталон {GOLD["case"]}, экстрактор: {extractor}, замечаний в результате: {len(findings)}']
    errors = [e for e in ERRORS if e['id'] in found]
    for e in errors:
        f = found[e['id']]
        mark = '✓' if f else ('✗' if e['required'] else '·')
        got = f'{f.finding_id} {f.type}: {f.calculation or f.title}' if f else 'не найдено'
        lines.append(f'  {mark} {e["id"]}{" *" if e["required"] else "  "} {e["title"][:70]:<70} → {got}')
    hit = {id(f) for f in found.values() if f}
    rest = [f for f in findings if id(f) not in hit]
    lines.append(f'  Вне эталона: {len(rest)} (ложные или ещё не размеченные)')
    lines += [f'    {f.finding_id} {f.type} [{f.severity}] {f.title[:90]}' for f in rest]
    req = [e for e in REQUIRED if found.get(e['id'])]
    lines.append(f'  Обязательные: {len(req)}/{len(REQUIRED)}, все: {sum(bool(f) for f in found.values())}/{len(errors)}')
    return '\n'.join(lines)


# ---------- эталон ----------

def test_gold_structure():
    ids = [e['id'] for e in ERRORS]
    assert len(ids) == len(set(ids))
    types = set(get_args(FindingType))
    assert sorted(e['type'] for e in REQUIRED) == ['arithmetic', 'threshold_mismatch', 'unit_mismatch', 'value_mismatch']
    for e in ERRORS:
        assert e['type'] in types and set(e['match']['types']) <= types, e['id']
        assert e['type'] in e['match']['types'], e['id']
        assert e['severity'] in ('error', 'warning', 'review'), e['id']
        assert e['evidence'] and all(ev['quote'] and ev['quote_source'] in ('package', 'condition')
                                     for ev in e['evidence']), e['id']
        for s in e['match'].get('sides', []):
            for k in ('file', 'text'):
                if s.get(k):
                    re.compile(s[k])
    for e in REQUIRED:                      # пара из двух файлов, обе цитаты, извлечение и расчёт
        assert len(e['evidence']) == 2 and len(e['match']['sides']) == 2, e['id']
        assert all(ev['file'] and 'requirement' in ev for ev in e['evidence']), e['id']
        assert e['calculation'], e['id']


def _gold_run(errors: list[dict]) -> list[Finding]:
    """Требования из эталона (как если бы экстрактор не ошибся) → солвер."""
    segs, reqs = [], []
    for e in errors:
        for ev in e['evidence']:
            i = len(segs)
            segs.append(Segment(segment_id=f's{i}', file=ev['file'], section=ev.get('section', ''),
                                loc=Loc(kind='para', para=i), text=ev['quote']))
            reqs.append(Requirement(req_id=f'r{i}', segment_id=f's{i}', quote=ev['quote'], **ev['requirement']))
    return check(reqs, segs)


@pytest.mark.parametrize('err', REQUIRED, ids=[e['id'] for e in REQUIRED])
def test_gold_matches_solver(err):
    """Каждая обязательная пара: солвер даёт ровно тип, серьёзность и расчёт из эталона, и сопоставление её узнаёт."""
    fs = _gold_run([err])
    assert [(f.type, f.severity, f.calculation) for f in fs] == [(err['type'], err['severity'], err['calculation'])]
    assert matches(err, fs[0])


def test_gold_all_required_together():
    fs = _gold_run(REQUIRED)
    found = score(fs, REQUIRED)
    assert all(found[e['id']] for e in REQUIRED), report(found, fs, 'эталонные требования')
    assert len(fs) == len(REQUIRED), report(found, fs, 'эталонные требования')


def test_matcher_rejects_wrong_pairs():
    g03 = next(e for e in REQUIRED if e['id'] == 'G03')
    fs = _gold_run([g03])
    f = fs[0].model_copy(deep=True)
    f.evidence[1].quote = f.evidence[1].quote.replace('2,75', '2,80')
    assert not matches(g03, f)
    f = fs[0].model_copy(update={'type': 'unit_mismatch'})
    assert not matches(g03, f)


# ---------- пакет через API ----------

def _use_llm() -> bool:
    from reviser.config import LLM_API_KEY
    return bool(LLM_API_KEY) and os.environ.get('E2E_NO_LLM', '') not in ('1', 'true', 'yes')


def run_api(paths: list[Path]) -> tuple[list[Finding], dict]:
    from fastapi.testclient import TestClient

    from reviser.api import app
    use_llm = _use_llm()
    with TestClient(app) as client:
        files = [('files', (p.name, p.read_bytes(), 'application/octet-stream')) for p in paths]
        r = client.post('/api/jobs', files=files, data={'use_llm': str(use_llm).lower()})
        assert r.status_code == 200, r.text
        job_id = r.json()['job_id']
        t0 = time.monotonic()
        while True:
            j = client.get(f'/api/jobs/{job_id}').json()
            if j['stage'] in ('done', 'failed'):
                break
            assert time.monotonic() - t0 < TIMEOUT, f'задача висит на этапе «{j["stage"]}» дольше {TIMEOUT:.0f} с'
            time.sleep(0.5)
    assert j['stage'] == 'done', j['error']
    res = j['result']
    return [Finding(**f) for f in res['findings']], res


def assert_required(findings: list[Finding], res: dict, errors: list[dict] = ERRORS) -> None:
    extractor = res['stats'].get('llm', {}).get('model', 'правила (--no-llm)')
    found = score(findings, errors)
    text = report(found, findings, extractor)
    print('\n' + text)
    missing = [e['id'] for e in REQUIRED if not found[e['id']]]
    assert not missing, f'нет обязательных: {", ".join(missing)}\n{text}'


def _doc(path: Path, blocks: list[tuple[str, str]]) -> Path:
    """blocks: (раздел, текст). Раздел — заголовок с номером, как в пакете: ingest берёт его в section."""
    d = Document()
    for i, (section, text) in enumerate(blocks, 1):
        title = section if re.match(r'^\d', section) else f'{i}. {section}'
        d.add_paragraph(title)
        d.add_paragraph(text)
    d.save(str(path))
    return path


@pytest.fixture(scope='module')
def synthetic_package(tmp_path_factory) -> list[Path]:
    """Цитаты эталона по своим файлам; .doc котельной — как .docx (LibreOffice в тесте не нужен)."""
    d = tmp_path_factory.mktemp('case1')
    by_file: dict[str, list[tuple[str, str]]] = {}
    for e in REQUIRED:
        for ev in e['evidence']:
            by_file.setdefault(ev['file'], []).append((ev.get('section') or e['title'], ev['quote']))
    return [_doc(d / (Path(name).stem + '.docx'), blocks) for name, blocks in by_file.items()]


@pytest.mark.e2e
def test_synthetic_package(synthetic_package):
    """Конвейер находит 4 обязательных на тексте, а не на готовых требованиях; без ключа — на правилах."""
    findings, res = run_api(synthetic_package)
    assert_required(findings, res, REQUIRED)


def _package_dir() -> Path | None:
    for cand in (os.environ.get('E2E_PACKAGE_DIR'), os.environ.get('REVISER_DEMO_DIR'), ROOT / GOLD['package']['dir']):
        if cand and Path(cand).is_dir():
            return Path(cand)
    return None


@pytest.mark.e2e
@pytest.mark.skipif(_package_dir() is None, reason='пакет «Хета» не в git: положите его в data/demo/ или задайте E2E_PACKAGE_DIR')
def test_case1_package():
    paths = sorted(p for p in _package_dir().iterdir() if p.suffix.lower() in {'.docx', '.doc', '.pdf'})
    findings, res = run_api(paths)
    graphic = {f['name'] for f in GOLD['package']['files'] if f.get('expected_status') == 'skipped_graphic'}
    statuses = {f['name']: f['status'] for f in res['files']}
    print('\nФайлы:', ', '.join(f'{n} — {s}' for n, s in statuses.items()))
    for name in graphic & set(statuses):
        assert statuses[name] == 'skipped_graphic', f'{name}: графика должна быть помечена, а не прочитана молча'
    assert_required(findings, res)
