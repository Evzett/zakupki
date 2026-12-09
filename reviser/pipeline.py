"""Сквозной конвейер: ingest -> extract (LLM или правила) -> НПА -> солвер -> рецензия и отчёт."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from .checkers.norm_value import check_norm_values
from .checkers.norms_status import check_status, norm_findings
from .checkers.solver import check, group_requirements
from .checkers.xrefs import xref_findings
from .checkers.vague import vague_findings
from .contracts import JobResult
from .extract.embed import embed_requirements
from .extract.norms import extract_norms
from .extract.prefilter import has_requirement
from .extract.rules import extract_rules
from .fix import propose_fixes
from .ingest import ingest
from .report import write_review, write_summary


def run(paths: list[Path], out_dir: Path, model: str | None = None, use_llm: bool = True,
        norms_online: bool = True, fixes: bool = True, progress=lambda stage: None,
        live: dict | None = None) -> JobResult:
    """live — словарь, куда пишется stats по ходу работы (шаги проверки на экране 07)."""
    t0 = time.perf_counter()
    paths = [Path(x) for x in paths]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    job = JobResult(job_id=uuid.uuid4().hex[:12], stage='ingest')
    stats: dict = live if live is not None else {}

    progress('ingest')
    segments, statuses, review_src = ingest(paths, out_dir / '_work')
    job.files = statuses
    stats['files'] = len(statuses)
    stats['segments'] = len(segments)

    progress('extract')
    cand = [s for s in segments if has_requirement(s.text)]
    stats['segments_to_llm'] = len(cand)
    t = time.perf_counter()
    if use_llm:
        from .config import LLM_MODEL
        from .extract.llm import extract_requirements
        model = model or LLM_MODEL
        reqs, llm_stats = extract_requirements(cand, model=model)
        if llm_stats.fallback_ids:                          # ZAKUP-64: LLM не ответил вовремя — добираем правилами
            miss = {s.segment_id for s in cand} & set(llm_stats.fallback_ids)
            rule_reqs = extract_rules([s for s in cand if s.segment_id in miss])
            reqs = reqs + rule_reqs
            stats['extract_fallback'] = {'reason': 'timeout' if llm_stats.timed_out else 'llm_error',
                                         'segments': len(miss), 'rule_requirements': len(rule_reqs)}
            for i, r in enumerate(reqs):                     # req_id должны остаться уникальными после слияния
                r.req_id = f'r{i}'
        stats['llm'] = {'model': model, 'cost_rub': round(llm_stats.cost, 4), 'calls': llm_stats.calls, 'prompt_tokens': llm_stats.prompt_tokens,
                        'completion_tokens': llm_stats.completion_tokens, 'invalid_json': llm_stats.invalid_json,
                        'timed_out': llm_stats.timed_out, 'errors': llm_stats.errors[:5]}
    else:
        reqs = extract_rules(cand)
    stats['seconds_extract'] = time.perf_counter() - t
    job.requirements = reqs
    job.norms = extract_norms(segments)

    progress('check')
    t = time.perf_counter()
    check_status(job.norms, online=norms_online)
    stats['seconds_norms'] = time.perf_counter() - t
    emb = embed_requirements(reqs) if use_llm else None
    stats['grouping'] = 'bge-m3' if emb else 'stems'
    findings = (check(reqs, segments, emb, stats) + norm_findings(job.norms, segments)
                + check_norm_values(reqs, job.norms, segments, emb)
                + xref_findings(segments, job.files, review_src)
                + vague_findings(segments, use_llm=use_llm, model=model))
    for i, f in enumerate(findings):
        f.finding_id = f'F{i + 1}'
    # группы параметров — те же, что сравнивал солвер: по ним строится матрица «параметр × файл» (экран 03)
    groups = [g.as_dict() for g in group_requirements(reqs, segments, emb)]
    job.findings = findings
    if fixes and findings:
        progress('fixes')
        t = time.perf_counter()
        stats['fixes'] = propose_fixes(findings, reqs, segments, use_llm=use_llm, model=model)
        stats['seconds_fixes'] = time.perf_counter() - t

    progress('report')
    review_files = write_review(job, segments, review_src, out_dir / 'review')
    summary = write_summary(job, out_dir / 'report.docx')
    job.downloads = {'report_docx': str(summary), 'review': [str(p) for p in review_files]}
    stats['seconds_total'] = time.perf_counter() - t0
    job.stats = stats
    job.stage = 'done'
    (out_dir / 'result.json').write_text(job.model_dump_json(indent=2), encoding='utf-8')
    (out_dir / 'groups.json').write_text(json.dumps(groups, ensure_ascii=False, indent=1), encoding='utf-8')
    (out_dir / 'review_src.json').write_text(json.dumps({k: str(v) for k, v in review_src.items()}, ensure_ascii=False),
                                             encoding='utf-8')
    (out_dir / 'segments.json').write_text(json.dumps([s.model_dump() for s in segments], ensure_ascii=False, indent=1),
                                           encoding='utf-8')
    return job
