#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
search_source.py - targeted section reader, keyword/regex search, and anchor context inspector
over outline.json. Keeps LLM context focused and verifiable.

Subcommands:
    section  OUTLINE_JSON --name SUBSTR [--max-chars 6000] [--start-anchor ANCHOR] [--offset N]
    search   OUTLINE_JSON --q QUERY [--regex] [--type TYPE] [--page N] [--limit 15]
    get      OUTLINE_JSON ANCHOR [ANCHOR ...] [--window 1]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys


def load_json(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def cmd_section(outline: dict, name: str, max_chars: int, start_anchor: str | None = None, offset: int = 0):
    nl = name.lower()
    matched = [
        b for b in outline.get("blocks", [])
        if b.get("type") != "figure_label" and nl in (b.get("section") or "").lower()
    ]
    total_blocks = len(matched)
    total_chars = sum(len(b.get("text", "")) for b in matched)

    start_idx = max(0, offset)
    if start_anchor:
        pos = next((i for i, b in enumerate(matched) if b.get("anchor") == start_anchor), None)
        if pos is None:
            print(json.dumps({
                "error": f"start_anchor '{start_anchor}' not found in section matching '{name}'",
                "query_section": name, "total_blocks": total_blocks, "total_chars": total_chars,
            }, ensure_ascii=False, indent=2))
            return 2
        start_idx = pos

    out, returned_chars = [], 0
    for b in matched[start_idx:]:
        tlen = len(b.get("text", ""))
        if returned_chars + tlen > max_chars and out:
            break
        out.append({"anchor": b["anchor"], "page": b["page"], "type": b["type"], "section": b["section"], "text": b["text"]})
        returned_chars += tlen

    next_idx = start_idx + len(out)
    truncated = next_idx < total_blocks
    next_anchor = matched[next_idx]["anchor"] if truncated else None
    print(json.dumps({
        "query_section": name,
        "total_blocks": total_blocks,
        "total_chars": total_chars,
        "start_index": start_idx,
        "returned_blocks": len(out),
        "returned_chars": returned_chars,
        "chars": returned_chars,
        "truncated": truncated,
        "next_anchor": next_anchor,
        "blocks": out,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_search(outline: dict, q: str, is_regex: bool, btype: str | None, page: int | None, limit: int):
    pat = re.compile(q, re.I) if is_regex else None
    ql = q.lower()
    hits = []
    for b in outline.get("blocks", []):
        if b.get("type") == "figure_label":
            continue
        if btype and b.get("type") != btype:
            continue
        if page and b.get("page") != page:
            continue
        txt = b.get("text", "")
        if (pat.search(txt) if pat else (ql in txt.lower())):
            hits.append({"anchor": b["anchor"], "page": b["page"], "type": b["type"], "section": b.get("section"), "snippet": txt[:360]})
            if len(hits) >= limit:
                break
    print(json.dumps({"query": q, "count": len(hits), "hits": hits}, ensure_ascii=False, indent=2))
    return 0


def cmd_get(outline: dict, anchors: list[str], window: int):
    blocks = outline.get("blocks", [])
    idx = {b["anchor"]: i for i, b in enumerate(blocks)}
    out = []
    for a in anchors:
        if a not in idx:
            out.append({"anchor": a, "found": False})
            continue
        i = idx[a]
        lo, hi = max(0, i - window), min(len(blocks), i + window + 1)
        out.append({
            "anchor": a, "found": True, "block": blocks[i],
            "context": [{"anchor": b["anchor"], "page": b["page"], "type": b["type"], "text": b["text"]} for b in blocks[lo:hi] if b["anchor"] != a],
        })
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("section")
    ps.add_argument("outline")
    ps.add_argument("--name", required=True)
    ps.add_argument("--max-chars", type=int, default=6000)
    ps.add_argument("--start-anchor", default=None)
    ps.add_argument("--offset", type=int, default=0)

    pq = sub.add_parser("search")
    pq.add_argument("outline")
    pq.add_argument("--q", required=True)
    pq.add_argument("--regex", action="store_true")
    pq.add_argument("--type", dest="btype", default=None)
    pq.add_argument("--page", type=int, default=None)
    pq.add_argument("--limit", type=int, default=15)

    pg = sub.add_parser("get")
    pg.add_argument("outline")
    pg.add_argument("anchors", nargs="+")
    pg.add_argument("--window", type=int, default=1)

    a = ap.parse_args(argv)
    if not os.path.exists(a.outline):
        print(json.dumps({"error": f"outline not found: {a.outline}"}))
        return 2
    outline = load_json(a.outline)
    if a.cmd == "section":
        return cmd_section(outline, a.name, a.max_chars, a.start_anchor, a.offset)
    if a.cmd == "search":
        return cmd_search(outline, a.q, a.regex, a.btype, a.page, a.limit)
    if a.cmd == "get":
        return cmd_get(outline, a.anchors, a.window)
    return 0


if __name__ == "__main__":
    sys.exit(main())
