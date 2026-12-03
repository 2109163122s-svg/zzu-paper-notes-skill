# Runtime Adaptation, Output Contract Compiler & Fallback Guide

## 1. Platform Paths & Budget

- **Skill installation root**: `/skills/weekly-skill` (resolve `scripts/parse_pdf.py`, `scripts/structure_notes.py`, and `templates/note-template.json` relative to `SKILL.md`).
- **Input root**: `/input/case.json`, `/input/task.md`, and any referenced PDF, JATS XML/JSON, DOCX, or Markdown files under `/input`.
- **Workspace**: `/app/work` for intermediate parsing (`parsed/document.json`, `scaffold.json`, `structured_notes.json`).
- **Deliverable root**: `/app/output/result.json` plus companion artifacts (`structured_notes.md`, `structured_notes.tsv`, `validation_report.json`) and any task-requested Office/PDF/PNG files.
- **Execution budget**: Up to 64 model requests and 900 seconds total wall time (16,384 tokens max per response). Always run `structure_notes.py init-partial --case /input/case.json --out /app/output/result.json` immediately after reading `/input/case.json`, then replace it atomically via `structure_notes.py compile` after validation passes.

## 2. Adapting to `output_contract` via `init-partial` and `compile`

Platform evaluation cases provide an `output_contract` inside `/input/case.json`. Because contracts vary across cases (some specify a strict JSON Schema with `additionalProperties: false` and custom field names like `summary`/`sections`/`evidence`, while others specify a required-field list), use the built-in compiler:

1. **Immediate Partial Checkpoint (`init-partial`)**:
   ```sh
   python /skills/weekly-skill/scripts/structure_notes.py init-partial --case /input/case.json --out /app/output/result.json
   ```
   Reads `/input/case.json`, preserves `case_id` verbatim, and populates every required contract key with type-valid initial `partial` values.

2. **Full Authoring & Validation (`validate`)**:
   Author `/app/work/structured_notes.json` using the canonical 3-layer structure (`paper_card`, `section_notes`, `knowledge_points`, `uncertainty_and_gaps`) and validate it against `scaffold.json` while emitting `/app/output/structured_notes.md` and `/app/output/structured_notes.tsv`.

3. **Contract Projection (`compile`)**:
   ```sh
   python /skills/weekly-skill/scripts/structure_notes.py compile \
     --notes /app/work/structured_notes.json \
     --case /input/case.json \
     --out /app/output/result.json
   ```
   `compile` maps the canonical note layers onto any contract-specific property names (`paper_card`/`card`, `section_notes`/`sections`, `knowledge_points`/`items`, `evidence_anchors`/`evidence`/`sources`, `summary`/`answer`), strips unallowed extra keys when `additionalProperties: false` is set, and runs an immediate contract schema check on the written `/app/output/result.json`.

## 3. Handling Edge & Failure Modes Honestly

| Scenario | Required Action | Status / Slot State |
|---|---|---|
| Two-column PDF with spanning titles/tables | Run `parse_pdf.py`; verify reading order and `continuation_of` table links in `scaffold.json`. | `status: "success"` |
| JATS XML (`.xml`), publisher JSON (`.json`), or `.docx` without PDF page numbers | Run `structure_notes.py scaffold` directly on the file; keep `page: null` and cite `anchor_id` (`paragraph_id`). Never invent `page: 1`. | `status: "success"` |
| Scanned PDF with no native text layer | Run `parse_pdf.py --ocr auto`; if Tesseract or language data is unavailable, render key pages (`--render-pages`) and record visual reading boundaries. | `status: "partial"`, slot state `unreadable` for unrecovered regions |
| Encrypted PDF without password or corrupted file | Capture the structured error from `parse_pdf.py` (exit code `1`); do not guess paper contents from the filename. | `status: "unreadable"` or `"error"` |
| Parameter, sample size (`N`), or condition not mentioned in the paper | Search `scaffold.json` across relevant sections; record the search scope and mark the slot `not_reported`. | Slot `state: "not_reported"` |
| Discrepancy between text and table/figure | Cite both anchors (e.g., paragraph block and table block) and describe both values without fabricating a reconciliation. | Slot `state: "conflicting"` |
