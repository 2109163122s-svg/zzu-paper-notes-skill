# `structured-paper-notes` (v2.0) — Evidence-Linked Scientific Literature Summarization & Structured Notes Skill

Target challenge: **阅读10｜文献总结与结构化笔记** (`product-arena-06-6d8cf72b`).

This directory contains a reusable Agent Skill (`SKILL.md`), a reusable JSON template (`templates/note-template.json`), and deterministic local Python utilities (`scripts/parse_pdf.py`, `scripts/structure_notes.py`) for converting scientific papers (**PDF, JATS XML/JSON, DOCX, Markdown, or LaTeX/plain text**) into section-aligned, premise-preserving, and source-verifiable structured notes (**JSON, Markdown, and TSV**).

> **Notice**: This package is a Skill-authoring deliverable. It contains no precomputed answers to official platform evaluation cases, no hidden test cases, and no fabricated benchmark scores. All formal cases are supplied by the evaluation platform at runtime.

## 1. Directory Layout (9 UTF-8 Text Files)

- `SKILL.md` — Primary Agent Skill instructions with valid YAML frontmatter (`name`, `description`, `compatibility`).
- `README.md` — Installation, CLI usage, architecture overview, and limitations.
- `requirements.txt` — Python runtime dependencies (`PyMuPDF>=1.24,<1.27`).
- `scripts/parse_pdf.py` — Column-aware scientific PDF parser emitting physical page coordinates, reading order, section headers, tables, and optional page PNG/SVG renders.
- `scripts/structure_notes.py` — Deterministic partial-result initializer (`init-partial`), multi-format scaffold builder (`scaffold`), lexical & context anchor search (`search`, `anchor --context N`), structural/verbatim-quote/numeric/deduplication validator (`validate --out-md --out-tsv`), and contract compiler (`compile`).
- `references/note-schema.md` — Field dictionary for `paper_card`, `section_notes`, `knowledge_points`, and `evidence_anchors`.
- `references/runtime.md` — Runtime contract adaptation (`case_id`, `output_contract`, `init-partial`, `compile`) and failure/degradation handling.
- `templates/note-template.json` — Reusable skeleton template for authoring `structured_notes.json`.
- `examples/minimal-case.json` — Explicitly labeled synthetic interface example showing the input/output contract and validated note structure.

## 2. Quick Start & Local Verification

```sh
# 0. Initialize an immediate honest partial result.json matching /input/case.json
python scripts/structure_notes.py init-partial --case /input/case.json --out /app/output/result.json

# 1. Parse a scientific PDF into column-ordered blocks and tables (skip for JATS XML/JSON, DOCX, or Markdown)
python scripts/parse_pdf.py paper.pdf --out work/parsed --ocr auto --time-budget 180

# 2. Build the deterministic section outline and source anchor index
python scripts/structure_notes.py scaffold work/parsed/document.json \
  --out work/scaffold.json --case-id "synthetic-demo-01"

# 3. Search anchors by keyword or inspect a specific anchor with surrounding paragraph context
python scripts/structure_notes.py search work/scaffold.json --query "temperature" --limit 10
python scripts/structure_notes.py anchor work/scaffold.json --id p0001-b0007 --context 1

# 4. Validate Agent-authored structured notes and emit Markdown + TSV views
python scripts/structure_notes.py validate \
  --scaffold work/scaffold.json \
  --notes work/structured_notes.json \
  --case examples/minimal-case.json \
  --out-md output/structured_notes.md \
  --out-tsv output/structured_notes.tsv \
  --report output/validation_report.json

# 5. Compile validated notes into the exact output_contract shape required by /input/case.json
python scripts/structure_notes.py compile \
  --notes work/structured_notes.json \
  --case examples/minimal-case.json \
  --out output/result.json
```
