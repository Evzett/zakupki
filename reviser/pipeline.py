"""Сквозной конвейер: ingest -> extract (LLM или правила) -> НПА -> солвер -> рецензия и отчёт."""
from __future__ import annotations

import json
import logging
import time
import uuid
from pathlib import Path

from .checkers.dedup import clean_findings
from .checkers.norm_value import check_norm_values
from .checkers.norms_status import check_status, norm_findings
from .checkers.solver import check, group_requirements
from .checkers.semantic import semantic_findings
from .checkers.structure import structure_findings
from .checkers.xrefs import xref_findings
from .checkers.vague import vague_findings
from .contracts import JobResult
from .extract.embed import embed_requirements
from .extract.norms import extract_norms
from .extract.prefilter import characteristic_rows, has_requirement
from .extract.rules import extract_rules
from .fix import propose_fixes
from .ingest import ingest
from .logs import ctx, safe_file
from .report import write_review, write_summary

log = logging.getLogger('reviser.pipeline')


def _byte_copies(paths) -> dict[str, str]:
    """Файлы с одинаковым содержимым: {имя копии: имя первого такого файла}."""
    import hashlib
    seen: dict[str, str] = {}
    out: dict[str, str] = {}
    for p in sorted(paths, key=lambda x: (len(Path(x).name), Path(x).name)):
        try:
            h = hashlib.md5(Path(p).read_bytes()).hexdigest()
        except OSError:
            continue
        if h in seen:
            out[Path(p).name] = seen[h]
        else:
            seen[h] = Path(p).name
    return out


def run(paths: list[Path], out_dir: Path, model: str | None = None, use_llm: bool = True,
        norms_online: bool = True, fixes: bool = True, progress=lambda stage: None,
        live: dict | None = None, job_id: str | None = None, reports: bool = True) -> JobResult:
    """live — словарь, куда пишется stats по ходу работы (шаги проверки на экране 07);
    job_id — id проверки из store (для журнала), иначе новый;
    reports=False — без Word-рецензий и сводного отчёта, только result.json (массовая проверка ЕИС, ZAKUP-84)."""
    t0 = time.perf_counter()
    paths = [Path(x) for x in paths]
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    job = JobResult(job_id=job_id or uuid.uuid4().hex[:12], stage='ingest')
    stats: dict = live if live is not None else {}
    clock = {'stage': None, 't': t0}

    def stage(name: str, **more) -> None:
        """Смена этапа: в журнал — сколько длился предыдущий, затем progress для экрана 07."""
        t = time.perf_counter()
        if clock['stage']:
            log.info('этап завершён', extra=ctx(job.job_id, clock['stage'], seconds=round(t - clock['t'], 2)))
        clock.update(stage=name, t=t)
        log.info('этап начат', extra=ctx(job.job_id, name, **more))
        progress(name)

    stage('ingest', use_llm=use_llm, files=[safe_file(p) for p in paths])
    segments, statuses, review_src = ingest(paths, out_dir / '_work')
    # одинаковые файлы («1875new (24).pdf» и «1875new (24) (1).pdf» из ЕИС): проверяем один раз,
    # иначе копия даёт «противоречия» сама с собой и удваивает замечания
    copies = _byte_copies(paths)
    if copies:
        segments = [s for s in segments if s.file not in copies]
        for st in statuses:
            if st.name in copies:
                st.note = f'копия файла {copies[st.name]}: не проверяется второй раз'
        stats['copies'] = copies
    from . import config as _cfg
    if use_llm and _cfg.OCR_ENABLED and any(s.status == 'skipped_graphic' for s in statuses):
        from .ocr import ocr_scans                      # сканы -> текст моделью с распознаванием картинок
        t_ocr = time.perf_counter()
        ocr_segs, ocr_usage = ocr_scans(paths, statuses, model=None)
        segments += ocr_segs
        stats['ocr'] = {'files': ocr_usage['files'], 'segments': len(ocr_segs),
                        'cost_rub': round(ocr_usage['cost'], 4), 'seconds': round(time.perf_counter() - t_ocr, 1)}
    from .fas import match_decisions, split_decisions
    segments, fas_docs = split_decisions(segments)     # решение ФАС в пакете — эталон, а не часть ТЗ
    for st in statuses:
        if st.name in fas_docs:
            st.note = 'решение ФАС: не проверяется как ТЗ, нарушения из него сверяются с замечаниями'
        elif st.name in getattr(split_decisions, 'papers', set()):
            st.note = 'документ ФАС (жалоба / предписание / уведомление): не проверяется как ТЗ'
    papers = sorted(getattr(split_decisions, 'papers', set()))
    if fas_docs or papers:   # и без модели: по этим спискам интерфейс ставит бейджи «Решение ФАС · эталон» / «Документ ФАС»
        stats['fas'] = {'files': list(fas_docs), 'papers': papers}
    job.files = statuses
    stats['files'] = len(statuses)
    stats['segments'] = len(segments)
    log.info('файлы разобраны', extra=ctx(job.job_id, 'ingest', segments=len(segments),
                                          files=[f'{safe_file(f.name)}: {f.status}' for f in statuses]))

    stage('extract')
    cand = [s for s in segments if has_requirement(s.text)]
    rows = [r for r in characteristic_rows([s for s in segments if '#ocr' not in s.segment_id])
            if r.segment_id not in {c.segment_id for c in cand}]
    cand += rows
    stats['characteristic_rows'] = len(rows)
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
            log.warning('модель не ответила, требования добраны правилами',
                        extra=ctx(job.job_id, 'extract', **stats['extract_fallback']))
        stats['llm'] = {'model': model, 'cost_rub': round(llm_stats.cost, 4), 'calls': llm_stats.calls, 'prompt_tokens': llm_stats.prompt_tokens,
                        'completion_tokens': llm_stats.completion_tokens, 'invalid_json': llm_stats.invalid_json,
                        'timed_out': llm_stats.timed_out, 'errors': llm_stats.errors[:5]}
    else:
        reqs = extract_rules(cand)
    stats['seconds_extract'] = time.perf_counter() - t
    job.requirements = reqs
    job.norms = extract_norms(segments)

    stage('check', requirements=len(reqs), norms=len(job.norms))
    t = time.perf_counter()
    check_status(job.norms, online=norms_online)
    stats['seconds_norms'] = time.perf_counter() - t
    emb = embed_requirements(reqs) if use_llm else None
    stats['grouping'] = 'bge-m3' if emb else 'stems'
    findings = (check(reqs, segments, emb, stats) + norm_findings(job.norms, segments)
                + check_norm_values(reqs, job.norms, segments, emb)
                + xref_findings([s for s in segments if '#ocr' not in s.segment_id], job.files, review_src)
                + vague_findings(segments, use_llm=use_llm, model=model, norms=job.norms)
                + structure_findings(segments, job.norms, files=job.files))
    if use_llm:
        findings += semantic_findings(segments, model=model, stats=stats,
                                      package_files=[f.name for f in job.files])
    findings = clean_findings(findings, segments, stats)
    if use_llm and fas_docs:
        for i, f in enumerate(findings):
            f.finding_id = f'F{i + 1}'
        findings += match_decisions(fas_docs, findings, segments, model=model, stats=stats)
    for i, f in enumerate(findings):
        f.finding_id = f'F{i + 1}'
    # группы параметров — те же, что сравнивал солвер: по ним строится матрица «параметр × файл» (экран 03)
    groups = [g.as_dict() for g in group_requirements(reqs, segments, emb)]
    job.findings = findings
    if fixes and findings:
        stage('fixes', findings=len(findings))
        t = time.perf_counter()
        stats['fixes'] = propose_fixes(findings, reqs, segments, use_llm=use_llm, model=model)
        stats['seconds_fixes'] = time.perf_counter() - t

    stage('report')
    if reports:
        review_files = write_review(job, segments, review_src, out_dir / 'review')
        summary = write_summary(job, out_dir / 'report.docx', segments)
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
    log.info('этап завершён', extra=ctx(job.job_id, 'report', seconds=round(time.perf_counter() - clock['t'], 2)))
    log.info('конвейер готов', extra=ctx(job.job_id, 'done', seconds=round(stats['seconds_total'], 2),
                                         cost=(stats.get('llm') or {}).get('cost_rub', 0.0),
                                         findings=len(findings), requirements=len(reqs)))
    return job
