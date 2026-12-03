# Structured Paper Notes — Field Dictionary & Anchor Specification

This reference defines the field dictionary, anchor granularity rules, and machine-vs-human verification boundaries used by `structured-paper-notes` (`scripts/structure_notes.py`).

## 1. Source Anchor Format (`evidence_anchors`)

Every claim in `paper_card`, `section_notes`, and `knowledge_points` must cite one or more source anchors from `scaffold.json`:

```json
{
  "anchor_id": "p0001-b0004",
  "page": 1,
  "section_id": "sec-02",
  "quote": "operating temperature was held at 350 C under 2.0 MPa H2 pressure"
}
```

- **`anchor_id`** *(string, required)*: Exact block or paragraph identifier emitted in `scaffold.json` (e.g., `p0001-b0004` for PDF blocks, `p0002-t01` for PDF tables, `md-p0003` for Markdown paragraphs, or the publisher/JATS `paragraph_id`).
- **`page`** *(integer or null)*: 1-based physical PDF page number when the source is a PDF; `null` when the input is an unpaginated JATS/Markdown source (never invent page `1` for unpaginated XML/JSON).
- **`section_id`** *(string)*: Identifier of the enclosing section in `scaffold.section_outline` (e.g., `sec-01`).
- **`quote`** *(string, required)*: Verbatim substring copied from the anchor's `text` in `scaffold.json`. The validator checks that `quote` occurs in the referenced anchor.

## 2. Standardized Paper Card (`paper_card`)

`paper_card` is a JSON object with six required slots so multiple papers in the same domain can be compared side-by-side:

| Slot Key | Required Content | Premise / Condition Requirement |
|---|---|---|
| `research_question` | Specific scientific problem, gap, or hypothesis addressed by the paper. | Target domain, phenomenon, or bottleneck being investigated. |
| `data_and_materials` | Datasets, samples, corpus size, splits, preprocessing, or chemical/biological materials. | Version identifiers, sample counts (`N`), filtering criteria, or synthesis purity. |
| `methodology_and_conditions` | Core experimental or computational method, baselines, and operating protocol. | Hyperparameters, temperature/pressure/time intervals, hardware, random seeds, or control groups. |
| `key_findings` | Primary quantitative and qualitative results reported by the authors. | Exact metric names, units, error bars/confidence intervals, and baseline comparison deltas. |
| `premises_and_assumptions` | Theoretical assumptions, regime boundaries, or prerequisites required for the conclusions to hold. | Explicit scope conditions (e.g., dilute regime, steady-state assumption, specific benchmark split). |
| `limitations_and_scope` | Author-stated limitations, failure modes, and out-of-scope scenarios. | Concrete failure conditions rather than generic boilerplate. |

Each slot has the structure:

```json
{
  "state": "reported",
  "summary": "Concise factual statement grounded in the source.",
  "conditions_or_scope": "Explicit experimental conditions, sample sizes, or validity bounds.",
  "evidence_anchors": [
    {
      "anchor_id": "p0002-b0003",
      "page": 2,
      "section_id": "sec-02",
      "quote": "exact supporting substring from p0002-b0003"
    }
  ]
}
```

Allowed `state` values:
- `reported`: Explicitly stated in the source material and backed by `evidence_anchors`.
- `not_reported`: Searched across the paper and not reported by the authors (`evidence_anchors` may be empty or cite the section inspected).
- `unreadable`: Present in a corrupted/scanned region or image without recoverable text.
- `missing_material`: Refers to an external supplement or file not provided in the input package.
- `conflicting`: Two locations in the paper report inconsistent values; cite both in `evidence_anchors` and explain the conflict in `summary`.

## 3. Section-Aligned Notes (`section_notes`)

`section_notes` is an ordered array of objects aligned with `scaffold.section_outline`. Its order must be monotonically non-decreasing with respect to `section_outline`:

```json
{
  "section_id": "sec-02",
  "section_title": "2. Experimental Setup and Catalyst Synthesis",
  "argument_role": "Establishes the controlled synthesis protocol and baseline comparison needed to test the hypothesis from Section 1.",
  "purpose": "Define material preparation, reactor conditions, and evaluation metrics.",
  "methods_and_conditions": "Prepared Pt/CeO2 via wet impregnation; tested at 300-450 C, GHSV = 24,000 mL/(g*h).",
  "findings": "Confirmed uniform dispersion with 2.1 nm mean particle diameter prior to catalytic testing.",
  "limitations_or_open_issues": "High-pressure aging beyond 50 h was deferred to Section 4.",
  "evidence_anchors": [
    {
      "anchor_id": "p0001-b0005",
      "page": 1,
      "section_id": "sec-02",
      "quote": "tested at 300-450 C, GHSV = 24,000 mL/(g*h)"
    }
  ]
}
```

## 4. Retrievable Knowledge Points (`knowledge_points`)

`knowledge_points` decomposes key concepts, variables, methods, datasets, findings, and limitations into atomic, deduplicated items:

```json
{
  "id": "kp-01",
  "category": "variable",
  "canonical_term": "Gas Hourly Space Velocity",
  "aliases": ["GHSV"],
  "statement": "Space velocity was fixed at 24,000 mL/(g*h) across all steady-state conversion runs.",
  "condition_or_scope": "Atmospheric pressure fixed-bed reactor, 300-450 C",
  "verification_mode": "machine_verified_quote",
  "evidence_anchors": [
    {
      "anchor_id": "p0001-b0005",
      "page": 1,
      "section_id": "sec-02",
      "quote": "GHSV = 24,000 mL/(g*h)"
    }
  ]
}
```

- **Deduplication rule**: No two entries in `knowledge_points` may share the same normalized `canonical_term`, nor may any entry's `aliases` collide with another entry's `canonical_term` or `aliases`. Merge synonymous occurrences into a single entry with multiple `evidence_anchors`.
- **`verification_mode`**: Either `"machine_verified_quote"` (directly verified by verbatim text anchor) or `"requires_human_confirmation"` (involves visual figure reading, complex formula interpretation, or ambiguous OCR).
