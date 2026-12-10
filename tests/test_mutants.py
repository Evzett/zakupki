"""Мутационный тест ревизора (ZAKUP-29): «а на другом ТЗ сработает?».

Проверяем сам инструмент на правилах (детерминированно, без сети и LLM): внедрённые ошибки находятся,
чистый пакет шума не даёт, отчёт и график пишутся.
"""
from __future__ import annotations

import json
from pathlib import Path

from bench.mutants import (TYPES, build_bases, evaluate, main, summarize, write_docx, write_package)


def test_bases_internally_consistent():
    """Чистый пакет (до мутации) не должен давать ни одного замечания — иначе фон смешается с ошибками."""
    bases = build_bases(10)
    _, warnings = evaluate(bases)
    assert warnings == [], warnings


def test_recall_full_on_rules():
    """На правилах находим все внедрённые ошибки каждого типа, без ложных (детерминированный нижний предел)."""
    results, _ = evaluate(build_bases(20))
    summary = summarize(results)
    assert summary['overall']['injected'] >= 20
    for t in TYPES:
        s = summary['by_type'].get(t)
        assert s and s['found'] == s['injected'] and s['recall'] == 1.0, (t, s)
    assert summary['overall']['fp'] == 0 and summary['overall']['precision'] == 1.0


def test_each_mutation_has_coordinates():
    """У каждой внедрённой ошибки есть координаты: файл, раздел, абзац и что на что заменили."""
    for base in build_bases(10):
        for m in base.mutations:
            assert m.find and m.repl and m.find != m.repl
            assert m.file in base.files and m.para >= 1 and m.section
            assert any(m.find in txt for _, txt in base.files[m.file])


def test_mutation_actually_changes_one_file(tmp_path: Path):
    base = build_bases(5)[0]
    m = base.mutations[0]
    clean = tmp_path / 'clean'
    clean.mkdir()
    mut = tmp_path / 'mut'
    mut.mkdir()
    write_package(base, clean)
    write_package(base, mut, mutate=m)
    from docx import Document
    before = '\n'.join(p.text for p in Document(str(clean / m.file)).paragraphs)
    after = '\n'.join(p.text for p in Document(str(mut / m.file)).paragraphs)
    assert m.find in before and m.repl in after and before != after


def test_main_writes_table_and_chart(tmp_path: Path):
    assert main(['--count', '10', '--out', str(tmp_path)]) == 0
    data = json.loads((tmp_path / 'mutants.json').read_text(encoding='utf-8'))
    assert data['summary']['overall']['found'] == data['summary']['overall']['injected']
    md = (tmp_path / 'mutants.md').read_text(encoding='utf-8')
    assert 'нашли' in md and 'из' in md
    assert (tmp_path / 'mutants.svg').read_text(encoding='utf-8').startswith('<svg')
