#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_result.py - initialize partial skeleton, render structured Markdown/JSON notes,
assemble /app/output/result.json (status strictly bound to --qa), and validate against
/input/case.json's output_contract.

Subcommands:
    init     --case CASE_JSON --out RESULT_JSON
    finalize --case CASE_JSON --outline OUTLINE_JSON --notes NOTES_JSON --out RESULT_JSON
             [--qa QA_JSON] [--answers ANSWERS_JSON] [--out-dir OUTPUT_DIR]
    validate --case CASE_JSON --result RESULT_JSON
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys

VALID_STATUSES = {"success", "partial", "undeterminable", "refused", "failed"}
PLACEHOLDER_RE = re.compile(r"\b(TODO|TBD|FIXME|PLACEHOLDER|INSERT_HERE)\b", re.I)


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def extract_contract_fields(case: dict) -> dict[str, str]:
    oc = case.get("output_contract")
    fields: dict[str, str] = {}
    if oc is None:
        return fields
    if isinstance(oc, list):
        for it in oc:
            if isinstance(it, str):
                fields[it] = "any"
            elif isinstance(it, dict) and (it.get("name") or it.get("field") or it.get("key")):
                fields[str(it.get("name") or it.get("field") or it.get("key"))] = str(it.get("type", "any"))
        return fields
    if isinstance(oc, dict):
        props = oc.get("properties") or oc.get("fields")
        if isinstance(props, dict):
            for k, v in props.items():
                fields[str(k)] = str(v.get("type", "any") if isinstance(v, dict) else (v if isinstance(v, str) else "any"))
            return fields
        if isinstance(props, list):
            return extract_contract_fields({"output_contract": props})
        if isinstance(oc.get("required_fields"), list):
            return {str(x): "any" for x in oc["required_fields"]}
        meta = {"schema", "description", "version", "format"}
        for k, v in oc.items():
            if k not in meta:
                fields[str(k)] = str(v.get("type", "any") if isinstance(v, dict) else (v if isinstance(v, str) else "any"))
    return fields


def extract_contract_keys(case: dict) -> list[str]:
    return list(extract_contract_fields(case).keys())


def coerce_by_type(val, t: str):
    tl = (t or "any").lower()
    if tl in ("array", "list"):
        if isinstance(val, list):
            return val
        if val is None or val == "":
            return []
        return [val]
    if tl in ("object", "dict"):
        return val if isinstance(val, dict) else ({"value": val} if val not in (None, "") else {})
    if tl in ("string", "str"):
        return "" if val is None else (val if isinstance(val, str) else json.dumps(val, ensure_ascii=False))
    if tl in ("integer", "int"):
        return int(val) if isinstance(val, (int, float)) else 0
    if tl in ("number", "float"):
        return float(val) if isinstance(val, (int, float)) else 0.0
    if tl in ("boolean", "bool"):
        return bool(val)
    return val


def case_id_of(case: dict) -> str:
    return str(case.get("case_id") or case.get("id") or "unknown_case")


def base_skeleton(case: dict) -> dict:
    res = {
        "case_id": case_id_of(case),
        "status": "partial",
        "parse_status": "pending",
        "case_status": "incomplete",
        "overall": "partial",
        "status_reason": "initialized partial skeleton before structured note generation completes",
        "sources": [],
        "evidence": [],
        "uncertainty": [],
        "not_reported": [],
        "unanswered_parts": [],
        "conflicts": [],
        "artifacts": [],
        "qa_summary": {},
        "verification": {"checks": []},
        "change_log": [],
    }
    for k, t in extract_contract_fields(case).items():
        if k not in res:
            res[k] = coerce_by_type(None, t)
    return res


def render_notes_md(notes: dict, outline: dict) -> str:
    title = notes.get("title") or (outline.get("sections", [{}])[0].get("title") if outline.get("sections") else "Structured Paper Notes")
    src = os.path.basename(outline.get("meta", {}).get("source", ""))
    lines = [
        "---",
        f"title: \"{title.replace(chr(34), chr(39))}\"",
        f"source: \"{src}\"",
        f"pages: {outline.get('meta', {}).get('pages', 1)}",
        "---",
        "",
        f"# {title}",
        "",
        "## 1. 论文卡片（Structured Paper Card）",
        "",
        "| 字段 | 内容 | 原文锚点 |",
        "|-|-|-|",
    ]
    card = notes.get("paper_card") or {}
    labels = [
        ("research_question", "研究问题"),
        ("data_and_cohort", "数据与样本"),
        ("methods_and_conditions", "方法与前提条件"),
        ("key_findings", "主要发现与数值"),
        ("conclusions", "核心结论"),
        ("limitations", "局限与适用边界"),
    ]
    for key, zh in labels:
        v = card.get(key)
        if isinstance(v, dict):
            txt = v.get("summary") or v.get("value") or ""
            ancs = ", ".join(f"`{e.get('anchor')}`(p.{e.get('page')})" for e in (v.get("evidence") or []) if e.get("anchor"))
            if not ancs and v.get("anchor"):
                ancs = f"`{v['anchor']}`(p.{v.get('page')})"
        else:
            txt = str(v or "*未报告 / not_reported*")
            ancs = ""
        lines.append(f"| **{zh}** | {txt.replace('|', '\\|')} | {ancs} |")

    lines.extend(["", "## 2. 章节对齐摘要（Section-Aligned Summaries）", ""])
    for ss in (notes.get("section_summaries") or []):
        ancs = " ".join(f"`{e.get('anchor')}`(p.{e.get('page')})" for e in (ss.get("evidence") or []) if e.get("anchor"))
        lines.append(f"### {ss.get('section', 'Untitled')} {ancs}")
        lines.append(ss.get("summary", ""))
        if ss.get("transition"):
            lines.append(f"- **论证承接**：{ss['transition']}")
        lines.append("")

    kps = notes.get("knowledge_points") or []
    if kps:
        lines.extend(["## 3. 可检索知识点清单（Knowledge Points）", "", "| 术语/知识点 | 缩写/别名 | 定义与关键事实 | 原文锚点 |", "|-|-|-|-|"])
        for kp in kps:
            term = kp.get("canonical_name") or kp.get("term") or kp.get("title") or ""
            aliases = ", ".join(kp.get("aliases") or [])
            desc = (kp.get("definition") or kp.get("summary") or "").replace("|", "\\|")
            ancs = ", ".join(f"`{e.get('anchor')}`(p.{e.get('page')})" for e in (kp.get("evidence") or []) if e.get("anchor"))
            if not ancs and kp.get("anchor"):
                ancs = f"`{kp['anchor']}`(p.{kp.get('page')})"
            lines.append(f"| **{term}** | {aliases} | {desc} | {ancs} |")
        lines.append("")

    if notes.get("not_reported") or notes.get("uncertainty") or notes.get("conflicts"):
        lines.extend(["## 4. 边界、未报告与待核对项", ""])
        for x in (notes.get("not_reported") or []):
            lines.append(f"- **[未报告]** {x}")
        for x in (notes.get("uncertainty") or []):
            lines.append(f"- **[待人工确认]** {x}")
        for x in (notes.get("conflicts") or []):
            lines.append(f"- **[原文冲突]** {x}")
        lines.append("")
    return "\n".join(lines)


def cmd_init(case_path: str, out_path: str):
    case = load_json(case_path)
    sk = base_skeleton(case)
    sk["change_log"].append({"at": utc_now(), "action": "init", "detail": "wrote partial result.json skeleton"})
    save_json(out_path, sk)
    print(json.dumps({"action": "init", "out": os.path.abspath(out_path), "case_id": sk["case_id"],
                      "contract_keys": extract_contract_keys(case)}, ensure_ascii=False, indent=2))
    return 0


def cmd_finalize(a):
    case = load_json(a.case)
    outline = load_json(a.outline)
    notes = load_json(a.notes)
    qa = load_json(a.qa) if a.qa and os.path.exists(a.qa) else None
    ans = load_json(a.answers) if a.answers and os.path.exists(a.answers) else {}

    prev = load_json(a.out) if os.path.exists(a.out) else base_skeleton(case)
    res = base_skeleton(case)
    if isinstance(prev.get("change_log"), list):
        res["change_log"] = list(prev["change_log"])

    out_dir = a.out_dir or os.path.dirname(os.path.abspath(a.out))
    os.makedirs(out_dir, exist_ok=True)
    notes_md = render_notes_md(notes, outline)
    with open(os.path.join(out_dir, "notes.md"), "w", encoding="utf-8") as f:
        f.write(notes_md)
    save_json(os.path.join(out_dir, "notes.json"), notes)
    if qa:
        save_json(os.path.join(out_dir, "qa_report.json"), qa)

    # Overlay explicit answers
    for k, v in ans.items():
        res[k] = v
    res["case_id"] = case_id_of(case)

    # Populate output_contract fields via coerce_by_type + alias_map and track unanswered_parts
    card = notes.get("paper_card") or {}
    alias_map = {
        "paper_card": card, "card": card, "structured_card": card,
        "section_summaries": notes.get("section_summaries") or [],
        "sections": notes.get("section_summaries") or [],
        "chapter_summaries": notes.get("section_summaries") or [],
        "outline_summary": notes.get("section_summaries") or [],
        "knowledge_points": notes.get("knowledge_points") or [],
        "concepts": notes.get("knowledge_points") or [],
        "key_points": notes.get("knowledge_points") or [],
        "terms": notes.get("knowledge_points") or [],
        "notes": notes_md, "notes_md": notes_md, "markdown_notes": notes_md,
        "summary": ans.get("summary") or f"Structured notes covering {len(notes.get('section_summaries') or [])} sections and {len(notes.get('knowledge_points') or [])} knowledge points.",
        "answer": ans.get("answer") or (card.get("conclusions") if isinstance(card.get("conclusions"), str) else ((card.get("conclusions") or {}).get("summary") or notes_md[:400])),
        "limitations": card.get("limitations") or {},
        "conclusions": card.get("conclusions") or {},
        "methods": card.get("methods_and_conditions") or {},
        "qa": qa or {}, "qa_report": qa or {},
    }
    unanswered = list(res.get("unanswered_parts") or [])
    for k, t in extract_contract_fields(case).items():
        if k in ans and ans[k] is not None:
            res[k] = coerce_by_type(ans[k], t)
        elif k in res and res[k] not in (None, "", [], {}):
            res[k] = coerce_by_type(res[k], t)
        elif k in alias_map:
            res[k] = coerce_by_type(alias_map[k], t)
        else:
            res[k] = coerce_by_type("", t)
            if k not in unanswered:
                unanswered.append(k)
    res["unanswered_parts"] = unanswered

    # Collect evidence from notes (card + section_summaries + knowledge_points) if top-level evidence is empty
    if not res.get("evidence"):
        evs = list(notes.get("evidence") or [])
        for f, v in (notes.get("paper_card") or {}).items():
            if isinstance(v, dict):
                for e in (v.get("evidence") or []):
                    if isinstance(e, dict):
                        evs.append({"field": f"paper_card.{f}", **e})
                if v.get("anchor"):
                    evs.append({"field": f"paper_card.{f}", "anchor": v["anchor"], "page": v.get("page"), "quote": v.get("quote")})
        for ss in (notes.get("section_summaries") or []):
            for e in (ss.get("evidence") or []):
                if isinstance(e, dict):
                    evs.append({"field": f"section:{ss.get('section')}", **e})
            if ss.get("anchor") and ss.get("quote"):
                evs.append({"field": f"section:{ss.get('section')}", "anchor": ss["anchor"], "page": ss.get("page"), "quote": ss.get("quote")})
        for kp in (notes.get("knowledge_points") or []):
            kp_name = kp.get("canonical_name") or kp.get("term") or kp.get("title")
            for e in (kp.get("evidence") or []):
                if isinstance(e, dict):
                    evs.append({"field": f"kp:{kp_name}", **e})
            if kp.get("anchor") and kp.get("quote"):
                evs.append({"field": f"kp:{kp_name}", "anchor": kp["anchor"], "page": kp.get("page"), "quote": kp.get("quote")})
        res["evidence"] = evs

    for k in ("not_reported", "uncertainty", "conflicts"):
        if notes.get(k):
            res[k] = list(res.get(k) or []) + [x for x in notes[k] if x not in (res.get(k) or [])]
    if outline.get("quality", {}).get("warnings"):
        for w in outline["quality"]["warnings"]:
            res["uncertainty"].append({"source": "extract_outline", **w})

    src_name = os.path.basename(outline.get("meta", {}).get("source", ""))
    if src_name and src_name not in res["sources"]:
        res["sources"].append(src_name)

    if qa:
        res["qa_summary"] = {"all_passed": qa.get("all_passed"), "error_count": qa.get("error_count"), "metrics": qa.get("metrics")}
    res["parse_status"] = "ok" if outline.get("blocks") else "empty"

    # Honest state machine: NEVER promote to 'success' without --qa passing
    explicit_status = ans.get("status") if isinstance(ans, dict) else None
    if explicit_status in VALID_STATUSES:
        res["status"] = explicit_status
        if ans.get("status_reason"):
            res["status_reason"] = ans["status_reason"]
    if qa is None:
        if explicit_status not in ("refused", "failed", "undeterminable"):
            res["status"] = "partial"
            res["status_reason"] = "notes assembled without deterministic QA verification (--qa not provided)"
    elif not qa.get("all_passed"):
        res["status"] = "partial"
        res["status_reason"] = f"QA reported {qa.get('error_count')} unresolved error(s)"
    elif unanswered and explicit_status not in ("refused", "failed", "undeterminable"):
        res["status"] = "partial"
        res["status_reason"] = f"Incomplete output_contract fields: {unanswered}"
    elif qa.get("all_passed"):
        if explicit_status not in ("refused", "failed", "undeterminable"):
            res["status"] = "success"
            n_unc = len(res.get("uncertainty") or [])
            if n_unc:
                res["status_reason"] = (
                    f"structured notes verified by 7-dimension QA ({qa['metrics']['evidence_verified']} anchors passed; "
                    f"{n_unc} declared uncertainty/caveat item(s))"
                )
            else:
                res["status_reason"] = f"structured notes verified by 7-dimension QA ({qa['metrics']['evidence_verified']} anchors passed)"
    elif res.get("status") not in VALID_STATUSES:
        res["status"] = "partial"

    blocked_status = res["status"] if res["status"] in ("refused", "failed", "undeterminable") else None
    res["case_status"] = "blocked" if blocked_status else ("complete" if res["status"] == "success" else "incomplete")
    res["overall"] = "blocked" if blocked_status else ("pass" if res["status"] == "success" else "partial")

    res["artifacts"] = [
        {"name": os.path.basename(a.out), "path": os.path.basename(a.out), "format": "json"},
        {"name": "notes.md", "path": "notes.md", "format": "markdown"},
        {"name": "notes.json", "path": "notes.json", "format": "json"},
        *([{"name": "qa_report.json", "path": "qa_report.json", "format": "json"}] if qa else []),
    ]
    qa_warns = (qa or {}).get("warnings") or []
    res["verification"] = {
        "checks": [
            {"name": "outline_parsed", "status": "skipped" if blocked_status else ("pass" if outline.get("blocks") else "fail")},
            {"name": "section_alignment_and_coverage", "status": "skipped" if blocked_status else ("pass" if (qa and not any(e.get("code") in ("unmatched_section", "section_order_mismatch", "insufficient_section_coverage") for e in qa.get("errors", []))) else ("fail" if qa else "warn"))},
            {"name": "evidence_and_numbers_verified", "status": "skipped" if blocked_status else ("pass" if (qa and qa.get("all_passed")) else ("fail" if qa else "warn"))},
            {"name": "uncertainty_and_warnings_audited", "status": "skipped" if blocked_status else ("warn" if (qa_warns or res["uncertainty"]) else "pass")},
            {"name": "output_contract_complete", "status": "skipped" if blocked_status else ("warn" if unanswered else "pass")},
            {"name": "zero_placeholders", "status": "fail" if PLACEHOLDER_RE.search(json.dumps(res, ensure_ascii=False)) else "pass"},
        ]
    }
    res["change_log"].append({"at": utc_now(), "action": "finalize", "status": res["status"], "evidence_count": len(res.get("evidence") or [])})
    save_json(a.out, res)
    print(json.dumps({"action": "finalize", "out": os.path.abspath(a.out), "status": res["status"],
                      "qa_all_passed": qa.get("all_passed") if qa else None, "evidence_count": len(res.get("evidence") or [])}, ensure_ascii=False, indent=2))
    return 0


def cmd_validate(case_path: str, result_path: str):
    case = load_json(case_path)
    res = load_json(result_path)
    errors, warnings = [], []
    if res.get("case_id") != case_id_of(case):
        errors.append(f"case_id mismatch: got {res.get('case_id')!r}, expected {case_id_of(case)!r}")
    not_rep = {str(x.get("field", x) if isinstance(x, dict) else x) for x in (res.get("not_reported") or [])}
    for k in extract_contract_keys(case):
        if k not in res:
            errors.append(f"missing output_contract field: {k}")
        elif res[k] is None and res.get("status") not in ("refused", "failed") and k not in not_rep:
            errors.append(f"output_contract field '{k}' is null and not listed in not_reported")
    if res.get("status") not in VALID_STATUSES:
        errors.append(f"invalid status: {res.get('status')!r}")
    if res.get("status") == "success" and not res.get("evidence"):
        errors.append("status=='success' but evidence list is empty")
    if PLACEHOLDER_RE.search(json.dumps(res, ensure_ascii=False)):
        errors.append("TODO/TBD/PLACEHOLDER found in result.json")
    print(json.dumps({"valid": not errors, "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
    return 0 if not errors else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("init"); pi.add_argument("--case", required=True); pi.add_argument("--out", required=True)
    pf = sub.add_parser("finalize")
    pf.add_argument("--case", required=True); pf.add_argument("--outline", required=True)
    pf.add_argument("--notes", required=True); pf.add_argument("--out", required=True)
    pf.add_argument("--qa", default=None); pf.add_argument("--answers", default=None); pf.add_argument("--out-dir", default=None)
    pv = sub.add_parser("validate"); pv.add_argument("--case", required=True); pv.add_argument("--result", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "init":
        return cmd_init(a.case, a.out)
    if a.cmd == "finalize":
        return cmd_finalize(a)
    if a.cmd == "validate":
        return cmd_validate(a.case, a.result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
