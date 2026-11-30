#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_notes.py - 6-dimension deterministic verifier for structured literature notes.

Checks (zero LLM calls):
  1. Section alignment: section_summaries reference real paper sections in original order
  2. Paper card completeness: 6 core card fields present (missing ones must be in not_reported)
  3. Anchor & page validity: every anchor exists in outline.json and page matches exactly
  4. Anti-hallucination quote & bidirectional numeric fidelity:
     - true sliding-window SequenceMatcher.ratio() + content-word coverage (never quick_ratio)
     - standalone numeric token Counter exact matching (blocks 5->15 substring traps)
     - reverse check: numbers in quote not present in source block fail with number_unsupported
  5. Knowledge-point deduplication: rejects duplicate normalized terms/concepts in knowledge_points
  6. Placeholder & empty check: blocks TODO/TBD/FIXME/empty summaries

Usage:
    python3 verify_notes.py OUTLINE_JSON NOTES_JSON [--out qa_report.json] [--strict]
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
from collections import Counter

CARD_REQUIRED_FIELDS = (
    "research_question",
    "data_and_cohort",
    "methods_and_conditions",
    "key_findings",
    "conclusions",
    "limitations",
)
PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|PLACEHOLDER|INSERT_HERE)\b", re.I)
NUM_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?%?(?![\d.])")
STOPWORDS = {
    "the", "and", "for", "that", "this", "with", "from", "were", "have", "been",
    "into", "than", "also", "such", "their", "these", "those", "which", "when",
}
NON_BODY_SECTIONS = {
    "references", "bibliography", "literature cited", "acknowledgements", "acknowledgments",
    "author contributions", "competing interests", "data availability", "code availability",
    "reporting summary", "supplementary information", "appendix", "keywords",
    "参考文献", "致谢", "附录", "关键词",
}
CORE_BODY_SECTIONS = {
    "abstract", "introduction", "background", "method", "methods", "methodology",
    "materials and methods", "online methods", "results", "discussion", "conclusion", "conclusions",
    "摘要", "引言", "方法", "结果", "讨论", "结论",
}
LIMITATION_CUE_RE = re.compile(
    r"\b(limitation(?:s)?|caveat(?:s)?|drawback(?:s)?|shortcoming(?:s)?|future\s+work|"
    r"remain(?:s)?\s+(?:unclear|unknown|to\s+be)|small\s+sample|did\s+not\s+(?:evaluate|assess|test|examine)|"
    r"cannot\s+rule\s+out|only\s+tested\s+in|restricted\s+to|not\s+yet\s+(?:clear|known|evaluated)|"
    r"局限(?:性)?|不足|尚不清楚|有待进一步|样本量较?小|仅限于|未评估)\b", re.I)


def strip_sec_prefix(s: str) -> str:
    return re.sub(r"^[\d\.\sIVXLC]+", "", norm(s)).strip(" .:")


def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def content_words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{4,}|[\u4e00-\u9fff]{2,}", norm(s)) if w not in STOPWORDS}


def num_tokens(s: str) -> Counter:
    return Counter(x.replace(",", "") for x in NUM_TOKEN_RE.findall(s or ""))


def best_window_ratio(qn: str, tn: str) -> float:
    if not qn or not tn:
        return 0.0
    if qn in tn:
        return 1.0
    lq = len(qn)
    if len(tn) <= lq * 1.4:
        return difflib.SequenceMatcher(None, qn, tn).ratio()
    step = max(1, lq // 4)
    win = int(lq * 1.25)
    best = 0.0
    for st in range(0, max(1, len(tn) - lq + 1), step):
        r = difflib.SequenceMatcher(None, qn, tn[st:st + win]).ratio()
        if r > best:
            best = r
    return best


def verify(outline: dict, notes: dict) -> dict:
    blocks = outline.get("blocks", [])
    by_anchor = {b["anchor"]: b for b in blocks}
    src_secs = [s["title"] for s in outline.get("sections", [])]
    src_sec_low = [norm(t) for t in src_secs]

    errors, warnings = [], []

    # 6. Placeholder scan across whole notes JSON
    if PLACEHOLDER_RE.search(json.dumps(notes, ensure_ascii=False)):
        errors.append({"code": "placeholder_found", "detail": "TODO/TBD/FIXME/PLACEHOLDER token found in notes"})

    # 2. Paper card completeness
    card = notes.get("paper_card") or {}
    not_rep = {str(x.get("field", x) if isinstance(x, dict) else x) for x in (notes.get("not_reported") or [])}
    card_present = 0
    for f in CARD_REQUIRED_FIELDS:
        val = card.get(f)
        has_val = bool(val) if not isinstance(val, dict) else bool(val.get("summary") or val.get("value") or val.get("items"))
        if has_val:
            card_present += 1
        elif f not in not_rep:
            errors.append({"code": "missing_card_field", "field": f,
                           "detail": f"paper_card.{f} is empty and not declared in not_reported"})

    # 1. Section alignment, original order & major-section coverage
    sec_sums = notes.get("section_summaries") or []
    matched_sec_indices = []
    for si, ss in enumerate(sec_sums):
        stitle = norm(ss.get("section") or ss.get("title") or "")
        if not (ss.get("summary") or "").strip():
            errors.append({"code": "empty_section_summary", "section": ss.get("section"), "detail": "empty section summary"})
        if src_sec_low:
            pos = next((i for i, t in enumerate(src_sec_low) if stitle and (stitle in t or t in stitle)), None)
            if pos is None:
                errors.append({"code": "unmatched_section", "section": ss.get("section"),
                               "detail": f"section '{ss.get('section')}' not found in paper's original sections"})
            else:
                matched_sec_indices.append(pos)
    if matched_sec_indices != sorted(matched_sec_indices):
        errors.append({"code": "section_order_mismatch",
                       "detail": f"section_summaries order {matched_sec_indices} violates paper's original order"})

    major_indices = []
    for i, t in enumerate(src_sec_low):
        base = strip_sec_prefix(t)
        if base in NON_BODY_SECTIONS:
            continue
        if i == 0 and len(t) > 55 and base not in CORE_BODY_SECTIONS:
            continue
        major_indices.append(i)
    matched_set = set(matched_sec_indices)
    major_covered = sum(1 for i in major_indices if i in matched_set)
    section_coverage = (major_covered / len(major_indices)) if major_indices else 1.0
    if len(major_indices) >= 2 and section_coverage < 0.80:
        missing_titles = [src_secs[i] for i in major_indices if i not in matched_set]
        errors.append({
            "code": "insufficient_section_coverage",
            "covered": major_covered,
            "major_total": len(major_indices),
            "coverage": round(section_coverage, 4),
            "missing_sections": missing_titles[:8],
            "detail": f"section_summaries cover only {major_covered}/{len(major_indices)} major sections ({section_coverage:.0%} < 80%)",
        })

    # 5. Knowledge-point deduplication (canonical_name + aliases)
    kps = notes.get("knowledge_points") or []
    seen_kp_keys = {}
    for ki, kp in enumerate(kps):
        key = norm(kp.get("canonical_name") or kp.get("term") or kp.get("title") or "")
        if not key:
            errors.append({"code": "empty_knowledge_point", "index": ki, "detail": "knowledge_point missing term/title"})
            continue
        all_keys = [key] + [norm(al) for al in (kp.get("aliases") or []) if norm(al)]
        dup_hit = next((k for k in all_keys if k in seen_kp_keys and seen_kp_keys[k][0] != ki), None)
        if dup_hit is not None:
            first_i, first_name = seen_kp_keys[dup_hit]
            errors.append({"code": "duplicate_knowledge_point", "term": dup_hit,
                           "detail": f"duplicate knowledge point/alias '{dup_hit}' collides with '{first_name}' (index {first_i} vs {ki})"})
        else:
            for k in all_keys:
                seen_kp_keys.setdefault(k, (ki, key))

    # 3 & 4. Collect all evidence items across card, section_summaries, knowledge_points, and top-level evidence
    ev_list = []
    for e in (notes.get("evidence") or []):
        if isinstance(e, dict):
            ev_list.append(("evidence", e))
    for f, v in card.items():
        if isinstance(v, dict):
            for e in (v.get("evidence") or []):
                if isinstance(e, dict):
                    ev_list.append((f"paper_card.{f}", e))
            if v.get("anchor"):
                ev_list.append((f"paper_card.{f}", v))
    for ss in sec_sums:
        for e in (ss.get("evidence") or []):
            if isinstance(e, dict):
                ev_list.append((f"section:{ss.get('section')}", e))
        if ss.get("anchor") and ss.get("quote"):
            ev_list.append((f"section:{ss.get('section')}", ss))
    for kp in kps:
        for e in (kp.get("evidence") or []):
            if isinstance(e, dict):
                ev_list.append((f"kp:{kp.get('term') or kp.get('title')}", e))
        if kp.get("anchor") and kp.get("quote"):
            ev_list.append((f"kp:{kp.get('term') or kp.get('title')}", kp))

    ev_ok = 0
    if not ev_list:
        errors.append({"code": "no_evidence", "detail": "notes contain zero evidence anchors"})

    for loc, ev in ev_list:
        anc = ev.get("anchor") or ev.get("block") or ev.get("block_id")
        pg = ev.get("page")
        quote = (ev.get("quote") or ev.get("excerpt") or "").strip()
        if not anc or anc not in by_anchor:
            errors.append({"code": "missing_anchor", "location": loc, "anchor": anc,
                           "detail": f"anchor '{anc}' not found in outline.json"})
            continue
        blk = by_anchor[anc]
        if pg is not None:
            try:
                if int(pg) != int(blk["page"]):
                    errors.append({"code": "page_mismatch", "location": loc, "anchor": anc,
                                   "detail": f"claimed page {pg} != actual page {blk['page']}"})
                    continue
            except Exception:
                errors.append({"code": "page_mismatch", "location": loc, "anchor": anc, "detail": f"invalid page '{pg}'"})
                continue
        if quote:
            qn, tn = norm(quote), norm(blk["text"])
            q_nums, b_nums = num_tokens(quote), num_tokens(blk["text"])
            bad_nums = [num for num, cnt in q_nums.items() if cnt > b_nums.get(num, 0)]
            if bad_nums:
                errors.append({"code": "number_unsupported", "location": loc, "anchor": anc,
                               "unsupported_numbers": bad_nums,
                               "detail": f"quote contains numbers {bad_nums} not matching block {anc}"})
                continue
            pre_b = r"(?<![a-z0-9.])" if qn[0].isdigit() else r"(?<![a-z0-9])"
            post_b = r"(?![a-z0-9]|\.\d)" if qn[-1].isdigit() else r"(?![a-z0-9])"
            wb_ok = bool(qn) and (
                re.search(rf"{pre_b}{re.escape(qn)}{post_b}", tn) is not None
                if (qn[0].isalnum() and qn[-1].isalnum())
                else qn in tn
            )
            if not wb_ok:
                if qn in tn:
                    errors.append({"code": "quote_mismatch", "location": loc, "anchor": anc,
                                   "detail": f"quote trims word or numeric boundary (e.g. '5 mg' inside '15 mg') in {anc}"})
                    continue
                ratio = best_window_ratio(qn, tn)
                missing_w = sorted(content_words(quote) - content_words(blk["text"]))
                if ratio < 0.96 or missing_w:
                    errors.append({"code": "quote_mismatch", "location": loc, "anchor": anc,
                                   "ratio": round(ratio, 3), "altered_terms": missing_w[:8],
                                   "detail": f"quote altered or not found verbatim in {anc} (ratio={ratio:.3f})"})
                    continue
        if loc.startswith("section:"):
            claimed_sec = norm(loc[len("section:"):])
            actual_sec = norm(blk.get("section") or "")
            if claimed_sec and actual_sec and claimed_sec not in actual_sec and actual_sec not in claimed_sec:
                warnings.append({
                    "code": "cross_section_evidence", "location": loc, "anchor": anc,
                    "claimed_section": loc[len("section:"):], "actual_section": blk.get("section"),
                    "detail": f"anchor {anc} belongs to section '{blk.get('section')}', not '{loc[len('section:'):]}'",
                })
        ev_ok += 1

    # 4b. Check standalone numbers inside summary/conditions/definition prose against cited source blocks
    REF_LABEL_NUM_RE = re.compile(r"\b(?:Fig(?:ure)?\.?|Table|Tab\.?|Section|Sec\.?|p\.?|图|表|第)\s*\d+", re.I)
    # Strip strain/cell-line/gene identifiers containing digits (e.g., C57BL/6, B6/129, 293T, HEK293T, 3T3, 4T1, HepG2, A549)
    BIO_ID_RE = re.compile(
        r"\b[A-Za-z][A-Za-z0-9\-]*/\d+[A-Za-z0-9\-]*\b|"
        r"\b(?:HEK)?293[A-Za-z0-9\-]*\b|\b(?:3T3|4T1|129[A-Za-z0-9/\-]*)\b|"
        r"\b(?:C57BL|BALB|NOD|SCID|Rag|IL|CD|CCR|CXCR|TLR|H3K|H2B|p53|HepG|A549|MCF|HCT|SW|U87|PC12|B16|CT26|EL4|RAW264)[A-Za-z0-9/\-\.]*\b",
        re.I,
    )

    COMP_RE = re.compile(r"([<>≤≥]=?)\s*(-?\d+(?:\.\d+)?)")

    def check_prose_numbers(loc: str, prose: str, ev_items: list[dict]):
        if not prose or not ev_items:
            return
        cleaned = BIO_ID_RE.sub(" ", REF_LABEL_NUM_RE.sub(" ", prose))
        p_nums = num_tokens(cleaned)
        p_comps = COMP_RE.findall(cleaned)
        if not p_nums and not p_comps:
            return
        src_union = Counter()
        src_comps = []
        valid_blocks = 0
        for e in ev_items:
            anc = e.get("anchor") or e.get("block") or e.get("block_id")
            if anc in by_anchor:
                valid_blocks += 1
                btxt = by_anchor[anc]["text"]
                src_union.update(num_tokens(btxt))
                src_comps.extend(COMP_RE.findall(btxt))
        if valid_blocks == 0:
            return
        bad = [num for num in p_nums if num not in src_union]
        if bad:
            errors.append({
                "code": "summary_number_unsupported",
                "location": loc,
                "unsupported_numbers": bad,
                "detail": f"summary/conditions in {loc} contain number(s) {bad} absent from its cited source block(s)",
            })
        for cop, cval in p_comps:
            same_val_ops = {bop for bop, bval in src_comps if bval == cval}
            if same_val_ops and cop not in same_val_ops:
                errors.append({
                    "code": "comparator_mismatch",
                    "location": loc,
                    "claim": f"{cop}{cval}",
                    "source_ops": sorted(same_val_ops),
                    "detail": f"comparator mismatch for {cval} in {loc}: summary has '{cop}' vs source {sorted(same_val_ops)}",
                })
                break

    for f, v in card.items():
        if isinstance(v, dict):
            prose = " ".join(str(v.get(k) or "") for k in ("summary", "value", "conditions"))
            evs = [e for e in (v.get("evidence") or []) if isinstance(e, dict)]
            if v.get("anchor"):
                evs.append(v)
            check_prose_numbers(f"paper_card.{f}", prose, evs)
    for ss in sec_sums:
        prose = " ".join(str(ss.get(k) or "") for k in ("summary", "transition"))
        evs = [e for e in (ss.get("evidence") or []) if isinstance(e, dict)]
        if ss.get("anchor"):
            evs.append(ss)
        check_prose_numbers(f"section:{ss.get('section')}", prose, evs)
    for kp in kps:
        prose = " ".join(str(kp.get(k) or "") for k in ("definition", "summary"))
        evs = [e for e in (kp.get("evidence") or []) if isinstance(e, dict)]
        if kp.get("anchor"):
            evs.append(kp)
        check_prose_numbers(f"kp:{kp.get('canonical_name') or kp.get('term') or kp.get('title')}", prose, evs)

    # Check whether paper_card.limitations evidence carries a genuine limitation/caveat cue
    lim_val = card.get("limitations")
    if lim_val and "limitations" not in not_rep:
        lim_quotes = [
            (e.get("quote") or e.get("excerpt") or "")
            for loc, e in ev_list if loc == "paper_card.limitations"
        ]
        if lim_quotes and not any(LIMITATION_CUE_RE.search(q) for q in lim_quotes):
            warnings.append({
                "code": "weak_limitation_evidence",
                "detail": "paper_card.limitations quotes contain no explicit limitation/caveat/boundary cue; verify this is an actual stated limitation",
            })

    metrics = {
        "card_completeness": round(card_present / len(CARD_REQUIRED_FIELDS), 4),
        "sections_summarized": len(sec_sums),
        "major_sections": len(major_indices),
        "section_coverage": round(section_coverage, 4),
        "knowledge_points": len(kps),
        "evidence_total": len(ev_list),
        "evidence_verified": ev_ok,
        "evidence_pass_rate": round(ev_ok / len(ev_list), 4) if ev_list else 0.0,
    }
    return {
        "schema": "weekly-skill.notes_qa/1",
        "all_passed": len(errors) == 0 and len(ev_list) > 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "metrics": metrics,
        "errors": errors,
        "warnings": warnings,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("outline_json")
    ap.add_argument("notes_json")
    ap.add_argument("--out", default=None)
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args(argv)
    rep = verify(load_json(a.outline_json), load_json(a.notes_json))
    if a.out:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        json.dump(rep, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 1 if (a.strict and not rep["all_passed"]) else 0


if __name__ == "__main__":
    sys.exit(main())
