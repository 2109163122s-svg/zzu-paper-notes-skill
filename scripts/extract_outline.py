#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
extract_outline.py - layout-aware scientific document outline, section tree, caption,
acronym, and limitation-cue extractor for structured literature note-taking.

Supports: PDF (12pt-gutter two-column safe, drop-cap recovery, multi-line title merge,
figure_label isolation, ONLINE METHODS exit from references, OCR fallback), Markdown, TXT.

Outputs in --out DIR (default ./work/outline):
    outline.json        blocks (pN-bM anchors, page, bbox, type, section, text),
                        sections tree (with block ranges), captions, acronyms,
                        limitation_cues, quality & warnings
    reading_brief.md    compact, token-friendly section-by-section digest for the Agent
    quality.json        per-page diagnostics & flagged page PNG paths

Exit codes: 0 ok; 2 input missing or encrypted PDF; 3 no backend; 4 no extractable text.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unicodedata
from collections import Counter, defaultdict

VERSION = "4.0.0"

LIGATURES = {
    "\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",
    "\ufb05": "st", "\ufb06": "st", "\u00ad": "",
}
CAPTION_RE = re.compile(
    r"^\s*(Figure|Fig\.?|FIGURE|FIG\.?|Table|TABLE|Tab\.|Scheme|Algorithm|Chart|"
    r"Supplementary\s+(?:Figure|Table|Fig\.?)|Extended\s+Data\s+(?:Fig\.?|Table)|图|表)\s*"
    r"(S?\d+[A-Za-z]?|[IVX]+)\s*[\.:：\|]?", re.U)
INLINE_FIG_REF_RE = re.compile(
    r"^\s*(?:Figure|Fig\.?|FIGURE|FIG\.?|Table|TABLE|Tab\.|Supplementary\s+(?:Figure|Table|Fig\.?)|"
    r"Extended\s+Data\s+(?:Fig\.?|Table))\s*S?\d+[A-Za-z0-9,\s\-–—]*\)", re.U)
HEADING_RE = re.compile(r"^\s*((?:\d+\.)*\d+\.?|[IVXLC]+\.|[A-H]\.|第[一二三四五六七八九十\d]+[章节部分])\s+\S")
KNOWN_HEADINGS = {
    "abstract", "introduction", "background", "related work", "related works", "method", "methods",
    "methodology", "materials and methods", "online methods", "star methods", "supplementary methods",
    "experimental procedures", "experimental", "experiments", "results", "results and discussion",
    "discussion", "conclusion", "conclusions", "summary", "limitations", "acknowledgments",
    "acknowledgements", "references", "bibliography", "appendix", "keywords", "data availability",
    "code availability", "author contributions", "competing interests", "reporting summary",
    "摘要", "关键词", "引言", "前言", "方法", "材料与方法", "结果", "讨论", "结论", "局限性", "参考文献", "致谢", "附录",
}
REF_HEADINGS = {"references", "bibliography", "参考文献", "literature cited"}
BANNER_WORDS = {
    "article", "research article", "letter", "review", "review article", "brief communication",
    "communication", "open", "open access", "nature communications", "nature immunology",
    "cellular & molecular immunology",
}
AXIS_TICK_RE = re.compile(r"^[\d\.\-\+%eE\s/,]+$")
GENOTYPE_RE = re.compile(r"\^\{?[+\-–/]+\}?")
METHOD_SPLIT_RE = re.compile(r"\b(ONLINE\s+METHODS|STAR\s+METHODS|SUPPLEMENTARY\s+METHODS|MATERIALS\s+AND\s+METHODS)\b")
ACRONYM_CAND_RE = re.compile(r"([A-Za-z][A-Za-z0-9\-\s]{2,110}?)\s*\(([A-Z][A-Za-z0-9\-]{1,10}s?)\)")
ACRONYM_LEAD_STOP = {
    "the", "a", "an", "of", "in", "on", "at", "to", "for", "with", "by", "as", "from", "and", "or",
    "that", "this", "these", "those", "is", "are", "was", "were", "be", "been", "being", "into",
    "using", "via", "called", "termed", "named", "known", "such", "both", "each", "between", "among",
    "recruits", "activates", "inhibits", "promotes", "induces", "mediates", "regulates", "expresses",
    "expressing", "expressed", "produces", "producing", "binds", "binding", "triggers", "drives",
    "including", "especially", "whereas", "while", "through", "during", "after", "before", "without",
}
LIMITATION_CUE_RE = re.compile(
    r"\b(limitation(?:s)?|caveat(?:s)?|drawback(?:s)?|shortcoming(?:s)?|future\s+work|"
    r"remain(?:s)?\s+(?:unclear|unknown|to\s+be\s+(?:determined|elucidated|investigated|explored))|"
    r"small\s+sample(?:\s+size)?|did\s+not\s+(?:evaluate|assess|test|examine)|cannot\s+rule\s+out|"
    r"only\s+tested\s+in|restricted\s+to|not\s+yet\s+(?:clear|known|evaluated)|"
    r"局限(?:性)?|不足之处|尚不清楚|有待进一步|样本量较?小|仅限于|未评估)\b", re.I)


METHOD_NARRATIVE_RE = re.compile(
    r"\b(?:were\s+(?:cross-linked|lysed|incubated|washed|centrifuged|cultured|harvested|stained|injected|extracted|analyzed)|"
    r"we\s+(?:performed|used|analyzed|isolated|collected))\b", re.I)
URL_HEADER_RE = re.compile(r"^(?:https?://|www\.)\S+$", re.I)


def is_caption_start(t: str) -> bool:
    if not CAPTION_RE.match(t) or INLINE_FIG_REF_RE.match(t):
        return False
    return True


def classify_caption_block(t: str) -> str:
    if not is_caption_start(t):
        return "paragraph"
    m = CAPTION_RE.match(t)
    rest = t[m.end():].strip() if m else ""
    # Bare label like "Fig. 4" or "Table 1" with no descriptive caption body
    if len(t) <= 14 or len(re.findall(r"[A-Za-z\u4e00-\u9fff]", rest)) < 4:
        return "figure_label"
    # Guard against methods prose starting with "Table 4. For ChIP immunoblotting assay, ... were cross-linked..."
    if len(t) > 400 and re.match(r"^\s*(?:Table|TABLE|Tab\.)", t) and METHOD_NARRATIVE_RE.search(t):
        return "paragraph"
    # Guard against accidental merge with long narrative paragraph lacking caption punctuation
    if len(t) > 2200 and not re.search(r"[\|\.:：]", t[:40]):
        return "paragraph"
    return "caption"


def trim_acronym_expansion(prefix: str, acr: str) -> str | None:
    # Do not cross sentence/clause boundaries
    seg = re.split(r"[\.;:,\(\)\[\]\n]", prefix)[-1].strip()
    words = [w for w in seg.split() if w]
    if len(words) < 2:
        return None
    words = words[-8:]
    base = acr[:-1] if (len(acr) >= 3 and acr.endswith("s") and acr[-2].isupper()) else acr
    letters = [c.lower() for c in base if c.isalpha()]
    if len(letters) < 2:
        return None

    def aligns(cand_words: list[str]) -> bool:
        if not cand_words or cand_words[0].lower() in ACRONYM_LEAD_STOP:
            return False
        if len(cand_words) > len(letters) + 3:
            return False
        # Build token chunks (split hyphenated words)
        chunks = []
        for w in cand_words:
            for part in re.split(r"[-/]", w):
                p = re.sub(r"[^a-z0-9]", "", part.lower())
                if p:
                    chunks.append(p)
        if not chunks:
            return False
        # First letter of acronym must match first letter of first chunk
        if chunks[0][0] != letters[0]:
            return False
        # Greedy sequential match of remaining acronym letters across chunks
        ci, pos = 0, 1
        for ch in letters[1:]:
            found = False
            # Prefer matching the start of the next chunk first
            for nci in range(ci + 1, len(chunks)):
                if chunks[nci][0] == ch:
                    ci, pos = nci, 1
                    found = True
                    break
            if not found:
                # Allow matching later inside current chunk (e.g., "Nu" in "nucleosome")
                idx_in = chunks[ci].find(ch, pos)
                if idx_in != -1:
                    pos = idx_in + 1
                    found = True
            if not found:
                return False
        return True

    # Prefer the shortest aligned suffix (trims leading verbs/articles cleanly)
    for start in range(len(words) - 1, -1, -1):
        cand = words[start:]
        if len(cand) >= 2 and aligns(cand):
            return " ".join(cand)
    return None


def norm_text(s: str) -> str:
    if not s:
        return ""
    for k, v in LIGATURES.items():
        s = s.replace(k, v)
    s = s.replace("\u00a0", " ").replace("\u2009", " ").replace("\u200b", "")
    return "".join(ch for ch in s if ch in "\t\n" or unicodedata.category(ch)[0] != "C" or (0xE000 <= ord(ch) <= 0xF8FF))


def is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (0x4E00 <= o <= 0x9FFF) or (0x3400 <= o <= 0x4DBF)


def join_lines(a: str, b: str) -> str:
    if not a:
        return b
    if not b:
        return a
    if a.endswith("-") and len(a) > 1 and a[-2].isalpha() and b[:1].islower():
        return a[:-1] + b
    if is_cjk(a[-1]) or is_cjk(b[0]):
        return a + b
    return a + " " + b


def probe() -> dict:
    info = {"python": sys.version.split()[0], "version": VERSION, "modules": {}, "binaries": {}}
    for mod in ("pymupdf", "fitz", "pdfplumber", "pypdf", "PIL", "pytesseract"):
        try:
            m = __import__(mod)
            info["modules"][mod] = getattr(m, "__version__", None) or getattr(m, "VersionBind", None) or "present"
        except Exception:
            info["modules"][mod] = None
    for b in ("pdftotext", "pdftoppm", "tesseract"):
        info["binaries"][b] = shutil.which(b)
    return info


# ----------------------------------------------------------------------------- layout-aware PDF helpers

def split_spans_gutter_safe(spans, page_w, page_no):
    spans = sorted(spans, key=lambda s: s[0])
    out, cur = [], []
    for sp in spans:
        if cur:
            gap = sp[0] - cur[-1][2]
            size = max(cur[-1][5], sp[5], 1.0)
            cut_x = (cur[-1][2] + sp[0]) / 2.0
            in_mid = (0.44 * page_w <= cut_x <= 0.56 * page_w)
            in_center = (0.36 * page_w <= cut_x <= 0.64 * page_w)
            if (in_mid and gap > max(0.95 * size, 8.5)) or (in_center and gap > max(1.15 * size, 0.015 * page_w)) or gap > max(2.8 * size, 0.06 * page_w):
                out.append(cur)
                cur = []
        cur.append(sp)
    if cur:
        out.append(cur)
    lines = []
    for grp in out:
        sizes = [sp[5] for sp in grp if sp[4].strip()]
        base_size = max(sizes) if sizes else 0.0
        main_cys = [(sp[1] + sp[3]) / 2 for sp in grp if sp[4].strip() and sp[5] >= base_size * 0.85]
        base_cy = statistics.median(main_cys) if main_cys else 0.0
        text, prev_x1 = "", None
        for idx_sp, sp in enumerate(grp):
            t, ts = sp[4], sp[4].strip()
            script = None
            if idx_sp > 0 and base_size > 0 and 0 < sp[5] <= base_size * 0.82 and 0 < len(ts) <= 16 and main_cys:
                cy = (sp[1] + sp[3]) / 2
                if cy < base_cy - 0.16 * base_size:
                    script = "^"
                elif cy > base_cy + 0.16 * base_size:
                    script = "_"
            if prev_x1 is not None and not script and sp[0] - prev_x1 > 0.15 * max(sp[5], 1) and not text.endswith(" ") and not t.startswith(" "):
                text += " "
            if script:
                body = ts if len(ts) == 1 else "{" + ts + "}"
                text = text.rstrip() + f"{script}{body}" + (" " if t.endswith(" ") else "")
            else:
                text += t
            prev_x1 = sp[2]
        text = re.sub(r"\s+", " ", norm_text(text)).strip()
        if not text:
            continue
        w_sizes = [sp[5] for sp in grp for _ in range(max(1, len(sp[4].strip()))) if sp[4].strip()]
        lines.append({
            "page": page_no, "x0": min(s[0] for s in grp), "y0": min(s[1] for s in grp),
            "x1": max(s[2] for s in grp), "y1": max(s[3] for s in grp), "text": text,
            "size": round(statistics.median(w_sizes), 2) if w_sizes else 0.0,
            "bold": all(s[6] for s in grp if s[4].strip()) if sizes else False, "src": "text",
        })
    return lines


def merge_same_baseline_fragments(lines, page_w):
    lines = sorted(lines, key=lambda l: (round((l["y0"] + l["y1"]) / 2, 1), l["x0"]))
    out = []
    for l in lines:
        merged = False
        cy = (l["y0"] + l["y1"]) / 2
        lh = max(l["y1"] - l["y0"], 1.0)
        for prev in reversed(out[-6:]):
            pcy = (prev["y0"] + prev["y1"]) / 2
            plh = max(prev["y1"] - prev["y0"], 1.0)
            gap = l["x0"] - prev["x1"]
            sz = max(prev["size"], l["size"], 8.0)
            cut_x = (prev["x1"] + l["x0"]) / 2
            across_gutter = (
                (0.40 * page_w <= cut_x <= 0.60 * page_w and gap > min(1.0 * sz, 9.0))
                or (prev["x1"] <= 0.505 * page_w and l["x0"] >= 0.495 * page_w and gap > 0.75 * sz)
            )
            if (abs(cy - pcy) <= 0.30 * min(lh, plh)
                    and abs((prev["size"] or sz) - (l["size"] or sz)) <= 0.7
                    and -1.5 <= gap <= max(1.45 * sz, 11.5)
                    and not across_gutter and prev["src"] == l["src"]):
                sep = "" if (is_cjk(prev["text"][-1]) or is_cjk(l["text"][0])) else " "
                prev["text"] = prev["text"].rstrip() + sep + l["text"].lstrip()
                prev["x1"] = max(prev["x1"], l["x1"])
                prev["y0"] = min(prev["y0"], l["y0"])
                prev["y1"] = max(prev["y1"], l["y1"])
                merged = True
                break
        if not merged:
            out.append(l)
    return out


def detect_columns(lines, page_w, body_size):
    body = [l for l in lines if len(l["text"]) >= 16 and body_size * 0.72 <= (l["size"] or body_size) <= body_size * 1.35]
    if len(body) < 6:
        return []
    xmin, xmax = min(l["x0"] for l in body), max(l["x1"] for l in body)
    span = xmax - xmin
    if span < 0.4 * page_w:
        return []
    narrow = [l for l in body if (l["x1"] - l["x0"]) < 0.56 * span]
    if len(narrow) < max(6, 0.30 * len(body)):
        return []
    bins = int(span) + 1
    occ = [0] * bins
    for l in narrow:
        for x in range(max(0, int(l["x0"] - xmin)), min(bins - 1, int(l["x1"] - xmin)) + 1):
            occ[x] += 1
    max_cross = max(1, int(0.08 * len(narrow)))
    gaps, x = [], 0
    while x < bins:
        if occ[x] <= max_cross:
            s = x
            while x < bins and occ[x] <= max_cross:
                x += 1
            if s > 0.22 * span and x < 0.78 * span and (x - s) >= 6:
                gaps.append((x - s, (s + x) / 2 + xmin))
        else:
            x += 1
    gaps.sort(key=lambda t: -t[0])
    chosen = []
    for _, g in gaps:
        if any(abs(g - p) < 0.25 * span for p in chosen):
            continue
        left_ls = [l for l in narrow if l["x1"] <= g]
        right_ls = [l for l in narrow if l["x0"] >= g]
        if len(left_ls) >= 3 and len(right_ls) >= 3:
            ly0, ly1 = min(l["y0"] for l in left_ls), max(l["y1"] for l in left_ls)
            ry0, ry1 = min(l["y0"] for l in right_ls), max(l["y1"] for l in right_ls)
            if min(ly1, ry1) - max(ly0, ry0) > 18:
                chosen.append(g)
                if len(chosen) == 2:
                    break
    return sorted(chosen)


def order_page(lines, page_w, body_size):
    gutters = detect_columns(lines, page_w, body_size)
    lines = sorted(lines, key=lambda l: (l["y0"], l["x0"]))
    if not gutters:
        for l in lines:
            l["col"] = 0
        return lines, 1
    out, region = [], []

    def col_of(l):
        for g in gutters:
            if l["x0"] < g - 2 and l["x1"] > g + 2:
                return -1
        return sum(1 for g in gutters if (l["x0"] + l["x1"]) / 2 > g)

    def flush():
        for c in range(len(gutters) + 1):
            out.extend(sorted([l for l in region if l["col"] == c], key=lambda l: (l["y0"], l["x0"])))
        region.clear()

    for l in lines:
        l["col"] = col_of(l)
        if l["col"] == -1:
            flush()
            out.append(l)
        else:
            region.append(l)
    flush()
    return out, len(gutters) + 1


def extract_pdf(path: str, out_dir: str, ocr_mode: str = "auto", lang: str = "eng", max_pages: int | None = None):
    try:
        import pymupdf as fitz
    except Exception:
        try:
            import fitz
        except Exception:
            fitz = None
    warnings = []
    if fitz is not None:
        doc = fitz.open(path)
        if doc.needs_pass and not doc.authenticate(""):
            doc.close()
            return {"fatal": "encrypted", "message": "PDF requires a password"}, 2
        n = min(doc.page_count, max_pages) if max_pages else doc.page_count
        sizes = [(doc[i].rect.width, doc[i].rect.height) for i in range(n)]
        pages_lines, page_q = [], []
        for i in range(n):
            page = doc[i]
            pw, ph = sizes[i]
            d = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_MEDIABOX_CLIP)
            ls = []
            for b in d.get("blocks", []):
                if b.get("type", 0) != 0:
                    continue
                for ln in b.get("lines", []):
                    if abs(ln.get("dir", (1, 0))[1]) > 0.3:
                        continue
                    spans = []
                    for s in ln.get("spans", []):
                        t = s.get("text", "")
                        if not t.strip():
                            continue
                        x0, y0, x1, y1 = s["bbox"]
                        bold = bool(s.get("flags", 0) & 16) or "bold" in s.get("font", "").lower()
                        spans.append((x0, y0, x1, y1, t, float(s.get("size", 0)), bold))
                    if spans:
                        ls.extend(split_spans_gutter_safe(spans, pw, i + 1))
            ls = merge_same_baseline_fragments(ls, pw)
            n_chars = sum(len(l["text"].replace(" ", "")) for l in ls)
            q = {"page": i + 1, "chars": n_chars, "ocr": False}
            if n_chars < 25 and ocr_mode != "off":
                if shutil.which("tesseract"):
                    with tempfile.TemporaryDirectory() as td:
                        png = os.path.join(td, "p.png")
                        page.get_pixmap(dpi=250).save(png)
                        r = subprocess.run(["tesseract", png, "stdout", "-l", lang], capture_output=True, text=True, timeout=90)
                        if r.returncode == 0 and r.stdout.strip():
                            q["ocr"] = True
                            y_cur = 50.0
                            for oln in [x.strip() for x in r.stdout.splitlines() if x.strip()]:
                                ls.append({"page": i + 1, "x0": 50.0, "y0": y_cur, "x1": pw - 50.0, "y1": y_cur + 12.0,
                                           "text": norm_text(oln), "size": 10.0, "bold": False, "src": "ocr"})
                                y_cur += 14.0
                if not q["ocr"]:
                    warnings.append({"code": "unreadable_page", "page": i + 1, "detail": "no text layer and OCR unavailable"})
                    fdir = os.path.join(out_dir, "flagged_pages")
                    os.makedirs(fdir, exist_ok=True)
                    page.get_pixmap(dpi=150).save(os.path.join(fdir, f"page_{i+1}.png"))
            pages_lines.append(ls)
            page_q.append(q)
        doc.close()
        backend = "fitz"
    elif shutil.which("pdftotext"):
        r = subprocess.run(["pdftotext", path, "-"], capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            return {"fatal": "extract_failed", "message": r.stderr[:300]}, 2
        pages_lines, sizes, page_q = [], [], []
        for idx, pt in enumerate(r.stdout.split("\f")):
            if not pt.strip() and idx > 0:
                continue
            ls, y = [], 50.0
            for ln in pt.splitlines():
                if ln.strip():
                    ls.append({"page": idx + 1, "x0": 50.0, "y0": y, "x1": 540.0, "y1": y + 12.0,
                               "text": norm_text(ln.strip()), "size": 10.0, "bold": False, "src": "text"})
                y += 14.0
            pages_lines.append(ls); sizes.append((612.0, 792.0))
            page_q.append({"page": idx + 1, "chars": len(pt.replace(" ", "")), "ocr": False})
        backend = "pdftotext"
    else:
        return {"fatal": "no_backend", "message": "PyMuPDF and pdftotext unavailable"}, 3

    # Character-weighted body font size
    weights = Counter()
    for p, ls in enumerate(pages_lines):
        h = sizes[p][1]
        for l in ls:
            if 5.5 <= (l["size"] or 0) <= 15.0 and 0.08 * h <= l["y0"] <= 0.92 * h and len(l["text"]) >= 15:
                weights[round(l["size"] * 2) / 2] += len(l["text"])
    body_size = float(weights.most_common(1)[0][0]) if weights else 10.0

    # Drop-cap recovery
    for p, ls in enumerate(pages_lines):
        drop_idx = set()
        for idx, l in enumerate(ls):
            ts = l["text"].strip()
            lh = l["y1"] - l["y0"]
            if len(ts) == 1 and ts.isupper() and (lh > 1.6 * body_size or (l["size"] or 0) > 1.5 * body_size):
                best = None
                for j, o in enumerate(ls):
                    if j != idx and 0 <= (o["x0"] - l["x1"]) <= 16 and l["y0"] - 4 <= o["y0"] <= l["y1"]:
                        if best is None or o["y0"] < best[0]:
                            best = (o["y0"], j)
                if best is not None:
                    o = ls[best[1]]
                    o["text"] = ts + o["text"]
                    o["x0"] = min(o["x0"], l["x0"])
                    drop_idx.add(idx)
        if drop_idx:
            pages_lines[p] = [l for idx, l in enumerate(ls) if idx not in drop_idx]

    # Header/footer removal
    n = len(pages_lines)
    hf_counts, hf_cands = Counter(), {}
    for p, ls in enumerate(pages_lines):
        h = sizes[p][1]
        seen = set()
        for k, l in enumerate(ls):
            if l["y0"] < 0.07 * h or l["y1"] > 0.93 * h:
                key = re.sub(r"\d+", "#", l["text"].lower()).strip()
                hf_cands[(p, k)] = key
                if key not in seen:
                    hf_counts[key] += 1
                    seen.add(key)
    thr = max(2, int(0.3 * n + 0.5))
    hf_skip = {pk for pk, key in hf_cands.items()
               if re.fullmatch(r"(page\s*)?[#ivxlc]+(\s*(/|of)\s*#)?", key, re.I) or (n >= 2 and hf_counts[key] >= thr)}

    raw_blocks = []
    for p, ls in enumerate(pages_lines):
        pw, ph = sizes[p]
        body_ls = [l for k, l in enumerate(ls) if (p, k) not in hf_skip]
        ordered, ncols = order_page(body_ls, pw, body_size)
        page_q[p]["columns"] = ncols
        cur = None
        for l in ordered:
            t = l["text"]
            low = re.sub(r"^[\d\.\sIVX]+", "", t.lower()).strip(" .:")
            is_banner = low in BANNER_WORDS or t.lower().startswith("doi:")
            is_head = (not is_banner and 3 <= len(t) <= 120 and (
                low in KNOWN_HEADINGS
                or (HEADING_RE.match(t) and (l["bold"] or (l["size"] or body_size) >= body_size * 1.12))
                or ((l["size"] or body_size) >= body_size * 1.25 and len(t.split()) <= 18 and not t.endswith("."))
            ))
            is_cap = is_caption_start(t)
            start_new = cur is None
            if cur is not None:
                prev = cur["_last"]
                lh = max(prev["y1"] - prev["y0"], body_size, 1.0)
                vgap = l["y0"] - prev["y1"]
                same_col = l.get("col") == prev.get("col")
                sz_l, sz_p = (l["size"] or body_size), (prev["size"] or body_size)
                size_jump = abs(sz_l - sz_p) > max(1.0, 0.12 * body_size)
                prev_end = bool(re.search(r"[\.\?!:。？！：]$", prev["text"]))
                prev_short = (prev["x1"] < cur["x1"] - 0.16 * max(cur["x1"] - cur["x0"], 1.0)) and prev_end
                same_title = (p == 0 and cur["_is_head"] and is_head and sz_l >= body_size * 1.25
                              and not size_jump and same_col and 0 <= vgap <= 1.2 * lh and not prev_end)
                if not same_title and (not same_col or vgap > 0.85 * lh or vgap < -0.5 * lh or size_jump or is_head or is_cap or cur["_is_head"] or prev_short):
                    start_new = True
            if start_new:
                if cur is not None:
                    raw_blocks.append(cur)
                cur = {"page": p + 1, "x0": l["x0"], "y0": l["y0"], "x1": l["x1"], "y1": l["y1"], "text": t,
                       "size": l["size"] or body_size, "col": l.get("col", 0), "src": l["src"],
                       "_last": l, "_is_head": is_head, "_is_cap": is_cap}
            else:
                cur["text"] = join_lines(cur["text"], t)
                cur["x0"] = min(cur["x0"], l["x0"]); cur["x1"] = max(cur["x1"], l["x1"]); cur["y1"] = max(cur["y1"], l["y1"])
                cur["_last"] = l
        if cur is not None:
            raw_blocks.append(cur)

    # Figure zones & unheaded references detection
    fig_y_bands, fig_pages = defaultdict(list), set()
    for b in raw_blocks:
        ts = b["text"].strip()
        if b["_is_cap"] and re.match(r"^\s*(Fig|FIG|Figure|FIGURE|图|Scheme|Chart|Extended Data Fig)", ts):
            fig_pages.add(b["page"])
            fig_y_bands[b["page"]].append((0.0, b["y0"]))
    auto_ref_idx = None
    for bi, b in enumerate(raw_blocks):
        if b["page"] >= max(2, int(n * 0.55)) and re.match(r"^(?:\[1\]|1\.)(?:\s|$)", b["text"].strip()):
            win = raw_blocks[bi:min(len(raw_blocks), bi + 16)]
            if (sum(1 for x in win if re.match(r"^(?:\[\d{1,3}\]|\d{1,3}\.)(?:\s|$)", x["text"].strip())) >= 3
                    and sum(1 for x in win if re.search(r"\b(?:19|20)\d{2}\b", x["text"])) >= 3):
                auto_ref_idx = bi
                break

    pre, per_page, in_refs = [], Counter(), False
    for bi, b in enumerate(raw_blocks):
        per_page[b["page"]] += 1
        anchor = f"p{b['page']}-b{per_page[b['page']]}"
        t = b["text"].strip()
        low = re.sub(r"^[\d\.\sIVX]+", "", t.lower()).strip(" .:")
        if auto_ref_idx is not None and bi == auto_ref_idx:
            in_refs = True
        in_fig = any(y0 <= b["y1"] <= y1 for (y0, y1) in fig_y_bands.get(b["page"], []))
        if low in BANNER_WORDS or t.lower().startswith("doi:") or (len(t) <= 60 and URL_HEADER_RE.match(t)):
            typ = "figure_label"
        elif low in KNOWN_HEADINGS or b["_is_head"] or (in_refs and t.isupper() and 2 <= len(t.split()) <= 5 and b["size"] >= body_size + 0.5):
            typ = "heading"
            if low in REF_HEADINGS:
                in_refs = True
            elif in_refs:
                in_refs = False
        elif b["_is_cap"]:
            typ = classify_caption_block(t)
        elif not in_refs and (
            (len(t) <= 2 and re.fullmatch(r"[A-Za-z0-9\+\-–%]+", t))
            or AXIS_TICK_RE.match(t)
            or (b["page"] in fig_pages and (
                (b["size"] < body_size * 0.80 and len(t) <= 80 and not re.search(r"[\.\?!。？！]$", t))
                or (in_fig and len(t) <= 45 and not re.search(r"[\.\?!。？！]$", t))
                or (len(t) <= 22 and not re.search(r"[\.\?!:。？！：]$", t))
                or (GENOTYPE_RE.search(t) and len(t) <= 45 and not re.search(r"[\.\?!。？！]$", t))
            ))
            or (len(t) <= 20 and b["size"] < body_size * 0.88 and not re.search(r"[\.\?!:。？！：]$", t))
        ):
            typ = "figure_label"
        elif in_refs:
            typ = "reference"
        else:
            typ = "paragraph"
        pre.append({"anchor": anchor, "page": b["page"],
                    "bbox": [round(b["x0"], 1), round(b["y0"], 1), round(b["x1"], 1), round(b["y1"], 1)],
                    "size": b["size"], "type": typ, "source_origin": b["src"], "text": t})

    # Merge adjacent split multi-line headings
    blocks = []
    for s in pre:
        if (blocks and s["type"] == "heading" and blocks[-1]["type"] == "heading"
                and s["page"] == blocks[-1]["page"] and abs(s["size"] - blocks[-1]["size"]) <= 0.8
                and not re.search(r"[\.\?!。？！]$", blocks[-1]["text"])):
            low_s = re.sub(r"^[\d\.\sIVX]+", "", s["text"].lower()).strip(" .:")
            vgap = s["bbox"][1] - blocks[-1]["bbox"][3]
            if low_s not in KNOWN_HEADINGS and -4 <= vgap <= 1.6 * max(s["size"], 10.0):
                blocks[-1]["text"] = blocks[-1]["text"].rstrip() + " " + s["text"].lstrip()
                blocks[-1]["bbox"] = [min(blocks[-1]["bbox"][0], s["bbox"][0]), min(blocks[-1]["bbox"][1], s["bbox"][1]),
                                      max(blocks[-1]["bbox"][2], s["bbox"][2]), max(blocks[-1]["bbox"][3], s["bbox"][3])]
                continue
        blocks.append(s)

    # Rescue ONLINE METHODS if swallowed into a reference block
    rescued = []
    for b in blocks:
        if b["type"] == "reference" and len(b["text"]) > 800 and METHOD_SPLIT_RE.search(b["text"]):
            m = METHOD_SPLIT_RE.search(b["text"])
            if m.start() > 0:
                rescued.append({**b, "text": b["text"][:m.start()].strip()})
            mt = m.group(1)
            rescued.append({**b, "type": "heading", "text": mt})
            rest = b["text"][m.end():].strip()
            if rest:
                rescued.append({**b, "type": "paragraph", "text": rest})
        else:
            rescued.append(b)
    blocks = rescued

    # Propagate section titles (keep unheaded references under "References" instead of previous section)
    cur_sec = None
    for b in blocks:
        if b["type"] == "heading":
            cur_sec = b["text"]
        elif b["type"] == "reference":
            cur_low = re.sub(r"^[\d\.\sIVX]+", "", (cur_sec or "").lower()).strip(" .:")
            if cur_low not in REF_HEADINGS:
                cur_sec = "References"
        b["section"] = cur_sec
        b.pop("size", None)

    meta = {"source": os.path.abspath(path), "format": "pdf", "backend": backend, "pages": n, "body_font_size": body_size}
    return build_outline_payload(meta, blocks, {"pages": page_q, "warnings": warnings}), (0 if blocks else 4)


def extract_text_or_md(path: str):
    raw = open(path, encoding="utf-8", errors="replace").read()
    blocks, cur_sec, in_refs, buf = [], None, False, []

    def flush():
        if not buf:
            return
        t = " ".join(buf).strip()
        buf.clear()
        if not t:
            return
        typ = classify_caption_block(t) if is_caption_start(t) else ("reference" if in_refs else "paragraph")
        blocks.append({"anchor": f"p1-b{len(blocks)+1}", "page": 1, "bbox": None, "type": typ,
                       "section": cur_sec, "source_origin": "text", "text": t})

    raw_lines = raw.splitlines()
    for li, ln in enumerate(raw_lines):
        s = ln.strip()
        if not s:
            flush()
            continue
        m = re.match(r"^(#{1,6})\s+(.+)$", s)
        low_s = re.sub(r"^[\d\.\sIVXLC]+", "", s.lower()).strip(" .:")
        is_plain_head = (
            not m and not buf and 3 <= len(s) <= 100 and not re.search(r"[\.\?!。？！]$", s)
            and (low_s in KNOWN_HEADINGS or (HEADING_RE.match(s) and len(s.split()) <= 12))
        )
        if m or is_plain_head:
            flush()
            ht = m.group(2).strip() if m else s
            cur_sec = ht
            low = re.sub(r"^[\d\.\sIVXLC]+", "", ht.lower()).strip(" .:")
            in_refs = low in REF_HEADINGS
            blocks.append({"anchor": f"p1-b{len(blocks)+1}", "page": 1, "bbox": None, "type": "heading",
                           "section": cur_sec, "source_origin": "text", "text": ht})
        else:
            buf.append(s)
    flush()
    meta = {"source": os.path.abspath(path), "format": os.path.splitext(path)[1].lstrip(".") or "txt", "backend": "text", "pages": 1}
    quality = {"pages": [{"page": 1, "chars": len(raw.replace(" ", "")), "ocr": False}], "warnings": []}
    return build_outline_payload(meta, blocks, quality), (0 if blocks else 4)


def build_outline_payload(meta: dict, blocks: list[dict], quality: dict) -> dict:
    # Build section tree with block ranges & character counts
    sections = []
    idx_heads = [i for i, b in enumerate(blocks) if b["type"] == "heading"]
    for hi, bi in enumerate(idx_heads):
        end = (idx_heads[hi + 1] - 1) if hi + 1 < len(idx_heads) else (len(blocks) - 1)
        sub = [b for b in blocks[bi:end + 1] if b["type"] not in ("figure_label",)]
        sections.append({
            "sec_id": f"SEC{hi+1:02d}",
            "title": blocks[bi]["text"],
            "anchor": blocks[bi]["anchor"],
            "page_start": blocks[bi]["page"],
            "page_end": blocks[end]["page"],
            "n_blocks": len(sub),
            "chars": sum(len(b["text"]) for b in sub),
        })
    captions = [{"anchor": b["anchor"], "page": b["page"], "section": b["section"], "text": b["text"]}
                for b in blocks if b["type"] == "caption"]
    # Extract acronyms and limitation cues for structured note drafting
    acronyms = {}
    limitation_cues = []
    for b in blocks:
        if b["type"] in ("figure_label", "reference"):
            continue
        t = b["text"]
        for m in ACRONYM_CAND_RE.finditer(t):
            acr = m.group(2).strip()
            if acr not in acronyms:
                exp = trim_acronym_expansion(m.group(1), acr)
                if exp:
                    acronyms[acr] = {"acronym": acr, "expansion": exp, "anchor": b["anchor"], "page": b["page"]}
        if LIMITATION_CUE_RE.search(t) and len(t) >= 35:
            limitation_cues.append({"anchor": b["anchor"], "page": b["page"], "section": b["section"], "snippet": t[:260]})
    meta["total_blocks"] = len(blocks)
    meta["sections"] = len(sections)
    meta["captions"] = len(captions)
    return {
        "schema": "weekly-skill.outline/1",
        "meta": meta,
        "sections": sections,
        "captions": captions,
        "acronyms": list(acronyms.values()),
        "limitation_cues": limitation_cues[:40],
        "blocks": blocks,
        "quality": quality,
    }


def write_reading_brief(outline: dict, out_path: str):
    lines = [f"# Reading Brief — {os.path.basename(outline['meta']['source'])}", ""]
    lines.append("## 1. Original Section Skeleton")
    for s in outline["sections"]:
        lines.append(f"- **{s['sec_id']}** `{s['anchor']}` (p.{s['page_start']}–{s['page_end']}, {s['n_blocks']} blocks, {s['chars']} chars): {s['title']}")
    lines.append("\n## 2. Captions (Figures & Tables)")
    for c in outline["captions"][:30]:
        lines.append(f"- `{c['anchor']}` (p.{c['page']}): {c['text'][:180]}")
    lines.append("\n## 3. Detected Acronyms")
    for a in outline["acronyms"][:30]:
        lines.append(f"- **{a['acronym']}**: {a['expansion']} (`{a['anchor']}`, p.{a['page']})")
    lines.append("\n## 4. Candidate Limitation / Caveat Cues")
    for lc in outline["limitation_cues"][:20]:
        lines.append(f"- `{lc['anchor']}` (p.{lc['page']}, {lc['section']}): {lc['snippet']}")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input_file", nargs="?")
    ap.add_argument("--out", default="work/outline")
    ap.add_argument("--ocr", default="auto", choices=["auto", "off", "force"])
    ap.add_argument("--lang", default="eng")
    ap.add_argument("--max-pages", type=int, default=None)
    ap.add_argument("--probe", action="store_true")
    a = ap.parse_args(argv)
    if a.probe or not a.input_file:
        print(json.dumps(probe(), ensure_ascii=False, indent=2))
        return 0
    if not os.path.exists(a.input_file):
        print(json.dumps({"fatal": "not_found", "path": a.input_file}))
        return 2
    t0 = time.time()
    os.makedirs(a.out, exist_ok=True)
    ext = os.path.splitext(a.input_file)[1].lower()
    if ext == ".pdf":
        data, code = extract_pdf(a.input_file, a.out, a.ocr, a.lang, a.max_pages)
    else:
        data, code = extract_text_or_md(a.input_file)
    if data is None or "fatal" in data:
        payload = data or {"fatal": "extract_failed", "message": "no data returned"}
        json.dump(payload, open(os.path.join(a.out, "quality.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(json.dumps(payload, ensure_ascii=False))
        return code if isinstance(code, int) and code != 0 else 2
    data["meta"]["elapsed_s"] = round(time.time() - t0, 2)
    json.dump(data, open(os.path.join(a.out, "outline.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump({"meta": data["meta"], **data["quality"],
               "counts": dict(Counter(b["type"] for b in data["blocks"]))},
              open(os.path.join(a.out, "quality.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    write_reading_brief(data, os.path.join(a.out, "reading_brief.md"))
    print(json.dumps({
        "out": os.path.abspath(a.out), "pages": data["meta"]["pages"], "sections": len(data["sections"]),
        "blocks": len(data["blocks"]), "captions": len(data["captions"]), "acronyms": len(data["acronyms"]),
        "limitation_cues": len(data["limitation_cues"]),
        "warnings": [w["code"] for w in data["quality"]["warnings"]], "elapsed_s": data["meta"]["elapsed_s"],
    }, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
