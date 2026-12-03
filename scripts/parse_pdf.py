#!/usr/bin/env python3
"""Evidence-preserving PDF extraction. Python 3.10+, PyMuPDF; no network access.

The parent checkpoints after each page. Extraction runs in a killable child so a
malformed PDF, native table routine, or OCR cannot consume the whole time budget.
Coordinates are PDF points in PyMuPDF's unrotated, top-left page coordinate space;
rendered evidence images use the displayed rotation, as recorded on each page.
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import importlib.metadata
import io
import json
import math
import multiprocessing as mp
import os
from pathlib import Path
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import unicodedata

VERSION = "1.0.0"
PARSER = "evidence-pdf-parser"


def warn(result, message):
    if message not in result["warnings"]:
        result["warnings"].append(message)


def bbox_union(items):
    boxes = [i["bbox"] for i in items]
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def overlap(a, b):
    area = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    return area / max(1, (a[2] - a[0]) * (a[3] - a[1]))


def normalized(text):
    # Source text is never replaced with this search/display helper.
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def finite_box(box):
    return len(box) == 4 and all(math.isfinite(float(v)) for v in box)


def text_lines(data, source="native"):
    """Split merged PDF blocks/lines at large span gaps before layout analysis."""
    lines, images = [], []
    for bi, block in enumerate(data.get("blocks", [])):
        if block.get("type") == 1:
            if finite_box(block.get("bbox", [])):
                images.append({"bbox": list(block["bbox"]), "kind": "image", "text": "",
                               "source": "native", "confidence": None,
                               "style": {"pixel_width": block.get("width"), "pixel_height": block.get("height")}})
            continue
        for li, line in enumerate(block.get("lines", [])):
            spans = [s for s in line.get("spans", []) if s.get("text") and finite_box(s.get("bbox", []))]
            groups = []
            for span in spans:
                if groups:
                    prev = groups[-1][-1]
                    gap = span["bbox"][0] - prev["bbox"][2]
                    if gap > max(18, 1.8 * max(prev.get("size", 10), span.get("size", 10))):
                        groups.append([])
                if not groups:
                    groups.append([])
                groups[-1].append(span)
            for group in groups:
                text = "".join(s["text"] for s in group)
                if not text.strip():
                    continue
                clean_spans = [{k: s[k] for k in ("text", "bbox", "font", "size", "flags", "color") if k in s} for s in group]
                size = max(s.get("size", 10) for s in group)
                lines.append({"bbox": bbox_union(group), "text": text, "spans": clean_spans,
                              "size": size, "bold": any(s.get("flags", 0) & 16 for s in group),
                              "origin": (bi, li), "source": source, "confidence": None,
                              "vertical": abs(line.get("dir", (1, 0))[1]) > 0.2})
    return lines, images


def gutter_cut(items, width):
    """Find a supported vertical gutter, allowing title/caption crossers.

    Crossers become horizontal band boundaries. They do not prevent a column
    split, unlike a projection over the entire page's occupied rectangles.
    """
    if len(items) < 4:
        return None
    lo = min(i["bbox"][0] for i in items)
    hi = max(i["bbox"][2] for i in items)
    span = hi - lo
    if span < width * 0.25:
        return None
    candidates = set()
    for item in items:
        x0, _, x1, _ = item["bbox"]
        candidates.update((x0 - 5, x1 + 5))
    best = None
    for x in sorted(candidates):
        if not lo + span * 0.22 < x < hi - span * 0.22:
            continue
        left, right, cross = [], [], []
        for item in items:
            if item["bbox"][2] <= x - 3:
                left.append(item)
            elif item["bbox"][0] >= x + 3:
                right.append(item)
            else:
                cross.append(item)
        if min(len(left), len(right)) < 2:
            continue
        ly = (min(i["bbox"][1] for i in left), max(i["bbox"][3] for i in left))
        ry = (min(i["bbox"][1] for i in right), max(i["bbox"][3] for i in right))
        if min(ly[1], ry[1]) - max(ly[0], ry[0]) < 5:
            continue
        # Dense crossers indicate prose word gaps, not a column gutter.
        if len(cross) > max(4, len(items) * 0.32):
            continue
        gap = min(i["bbox"][0] for i in right) - max(i["bbox"][2] for i in left)
        if gap < 10:
            continue
        score = min(len(left), len(right)) * 3 + len(left) + len(right) - 3 * len(cross) + min(gap, 40) / 8
        if best is None or score > best[0]:
            best = (score, x, left, right, cross)
    return best


def xy_order(items, width, depth=0):
    if len(items) < 2 or depth > 12:
        return sorted(items, key=lambda i: (i["bbox"][1], i["bbox"][0]))
    cut = gutter_cut(items, width)
    if cut:
        _, x, left, right, cross = cut
        if not cross:
            return xy_order(left, width, depth + 1) + xy_order(right, width, depth + 1)
        # Combine overlapping spanning lines into one boundary so a multi-line
        # title does not interleave with a nearby column's first paragraph.
        bands = []
        for item in sorted(cross, key=lambda i: (i["bbox"][1], i["bbox"][0])):
            if bands and item["bbox"][1] <= bands[-1][1] + 2:
                bands[-1][1] = max(bands[-1][1], item["bbox"][3])
                bands[-1][2].append(item)
            else:
                bands.append([item["bbox"][1], item["bbox"][3], [item]])
        pending = left + right
        ordered = []
        for y0, y1, spanning in bands:
            before = [i for i in pending if (i["bbox"][1] + i["bbox"][3]) / 2 < y0]
            before_ids = {id(i) for i in before}
            pending = [i for i in pending if id(i) not in before_ids]
            ordered.extend(xy_order(before, width, depth + 1))
            ordered.extend(sorted(spanning, key=lambda i: (i["bbox"][1], i["bbox"][0])))
        ordered.extend(xy_order(pending, width, depth + 1))
        return ordered
    # Recursive horizontal XY cuts at genuine blank strips.
    by_y = sorted(items, key=lambda i: (i["bbox"][1], i["bbox"][0]))
    bottom, split, largest = by_y[0]["bbox"][3], None, 0
    for idx, item in enumerate(by_y[1:], 1):
        gap = item["bbox"][1] - bottom
        if gap > largest and gap > 8:
            split, largest = idx, gap
        bottom = max(bottom, item["bbox"][3])
    if split is not None:
        return xy_order(by_y[:split], width, depth + 1) + xy_order(by_y[split:], width, depth + 1)
    return by_y


CAPTION = re.compile(r"^\s*(?:fig(?:ure)?\.?|table|图|表)\s*[\dIVX]+[\s.:：)\-]", re.I)
HEADING = re.compile(r"^(?:(?:\d+(?:\.\d+){0,4})[.)]?\s+\S|(?:abstract|introduction|conclusions?|references|acknowledg(?:e)?ments|appendix(?:\s+[A-Z])?)\s*$)", re.I)
EQUATION = re.compile(r"[=≈≃≡≤≥∑∫∏√∞]")


def classify(line, body_size):
    text = normalized(line["text"])
    if CAPTION.match(text):
        return "caption"
    if len(text) < 160 and (line["size"] >= body_size * 1.23 or
                           (HEADING.match(text) and (line["bold"] or line["size"] >= body_size * 1.03 or len(text.split()) < 5))):
        return "heading"
    symbols = len(re.findall(r"[=+−×÷∑∫∏√^_{}<>≈≤≥]", text))
    if EQUATION.search(text) and len(text) < 200 and symbols >= 2 and len(text.split()) < 22:
        return "equation"
    return "paragraph"


def group_lines(lines, width):
    sizes = [i["size"] for i in lines for _ in range(min(len(i["text"]), 100))]
    body_size = statistics.median(sizes) if sizes else 10
    output = []
    for line in xy_order(lines, width):
        kind = classify(line, body_size)
        b = {"bbox": line["bbox"], "kind": kind, "text": line["text"], "source": line["source"],
             "confidence": line.get("confidence"), "spans": line.get("spans", []),
             "style": {"font_size": line["size"], "bold": line["bold"], "body_font_size": body_size},
             "_origin": line["origin"]}
        if line.get("vertical"):
            b["style"]["non_horizontal"] = True
        if output:
            prev = output[-1]
            a, c = prev["bbox"], b["bbox"]
            same_origin = prev["_origin"][0] == line["origin"][0]
            aligned = abs(a[0] - c[0]) < max(12, body_size * 1.4)
            nearby = -2 <= c[1] - a[3] <= body_size * 0.8
            size_match = abs(prev["style"]["font_size"] - line["size"]) < 0.7
            if (kind == prev["kind"] and kind in ("paragraph", "caption") and same_origin and aligned
                    and nearby and size_match and prev["source"] == b["source"]
                    and not b["style"].get("non_horizontal")):
                prev["text"] += "\n" + b["text"]
                prev["bbox"] = bbox_union([prev, b])
                prev["spans"].extend(b["spans"])
                if prev["source"] == "ocr":
                    prev["confidence"] = round(statistics.mean(s["confidence"] for s in prev["spans"]), 3)
                continue
        output.append(b)
    for block in output:
        block.pop("_origin", None)
        block["normalized_text"] = normalized(block["text"])
    return output


def get_tables(page, input_path, password, page_number, warnings):
    tables = []
    if hasattr(page, "find_tables"):
        try:
            found = page.find_tables()
            for t in found.tables:
                raw_rows = t.extract()
                if raw_rows and any(any(c for c in row) for row in raw_rows):
                    # Re-read each detected cell from native spans. Some table
                    # engines detach decimal dots; never repair them by guessing.
                    rows = []
                    for ri, row in enumerate(raw_rows):
                        geometry = t.rows[ri].cells if ri < len(t.rows) else []
                        cells = []
                        for ci, value in enumerate(row):
                            box = geometry[ci] if ci < len(geometry) else None
                            exact = page.get_textbox(box) if box else ""
                            cells.append(exact if exact.strip() else ("" if value is None else str(value)))
                        rows.append(cells)
                    tables.append({"bbox": list(t.bbox), "rows": rows, "raw_extractor_rows": raw_rows,
                                   "source": "native", "extractor": "pymupdf.find_tables+native_cell_text"})
                    if any(c is None for row in raw_rows for c in row):
                        warnings.append("Table has empty or merged cells; empty strings are unresolved cells, not inferred values.")
            return tables
        except Exception:
            warnings.append("PyMuPDF table detection failed; trying optional pdfplumber.")
    try:
        import pdfplumber
    except ImportError:
        warnings.append("Table extraction unavailable on this PyMuPDF version; pdfplumber is not installed.")
        return tables
    try:
        with pdfplumber.open(str(input_path), password=password or None) as pdf:
            for table in pdf.pages[page_number - 1].find_tables():
                rows = table.extract()
                if rows:
                    tables.append({"bbox": list(table.bbox), "rows": [["" if c is None else str(c) for c in row] for row in rows],
                                   "source": "native", "extractor": "pdfplumber"})
    except Exception:
        warnings.append("Optional pdfplumber table extraction failed; raw text retained.")
    return tables


def needs_ocr(lines, images, width, height):
    text = "".join(i["text"] for i in lines)
    bad = text.count("�")
    image_area = sum(max(0, (i["bbox"][2] - i["bbox"][0]) * (i["bbox"][3] - i["bbox"][1])) for i in images)
    little = len(re.sub(r"\s", "", text)) < 32
    # A native running header is not a usable text layer for a scanned body.
    # Check spatial coverage, so image-rich native pages with real body text are
    # not automatically sent through OCR merely because they contain figures.
    body = [line for line in lines if line["bbox"][1] >= height * 0.09
            and line["bbox"][3] <= height * 0.91]
    body_chars = sum(len(re.sub(r"\s", "", line["text"])) for line in body)
    scan_body = image_area > width * height * 0.35 and body_chars < 32
    return (little and (image_area > width * height * 0.15 or not text.strip())) or scan_body or bad >= max(3, len(text) * 0.02)


def ocr_lines(page, language, seconds):
    """Use system Tesseract TSV, without shell or model downloads.

    TSV confidence is the engine's 0..100 word score, not a probability. Rendering
    disables page rotation temporarily so OCR/native coordinates use one space.
    """
    exe = shutil.which("tesseract")
    if not exe:
        return [], "System tesseract unavailable; scan text unresolved."
    started = time.monotonic()
    try:
        langs = subprocess.run([exe, "--list-langs"], capture_output=True, timeout=min(5, seconds), check=False)
        available = set(langs.stdout.decode("utf-8", "replace").splitlines()[1:])
        if langs.returncode or any(lang not in available for lang in language.split("+")):
            return [], "Requested Tesseract language is unavailable; scan text unresolved."
        import fitz
        rotation = page.rotation
        page.set_rotation(0)
        try:
            bounds = page.rect
            # Bound both pixel count and the subprocess wall clock.
            scale = min(2.0, math.sqrt(16_000_000 / max(1, bounds.width * bounds.height)))
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, colorspace=fitz.csRGB)
        finally:
            page.set_rotation(rotation)
        with tempfile.TemporaryDirectory(prefix="evidence-ocr-") as tmp:
            image = Path(tmp) / "page.png"
            pix.save(str(image))
            remaining = max(0.1, seconds - (time.monotonic() - started))
            run = subprocess.run([exe, str(image), "stdout", "-l", language, "tsv"],
                                 capture_output=True, timeout=remaining, check=False)
        if run.returncode:
            return [], "Tesseract failed; scan text unresolved (stderr withheld)."
        grouped = collections.defaultdict(list)
        for word in csv.DictReader(io.StringIO(run.stdout.decode("utf-8", "replace")), delimiter="\t", quoting=csv.QUOTE_NONE):
            if word.get("level") != "5" or not word.get("text", "").strip():
                continue
            x, y, w, h = (float(word[k]) for k in ("left", "top", "width", "height"))
            key = tuple(word[k] for k in ("block_num", "par_num", "line_num"))
            grouped[key].append({"text": word["text"], "bbox": [x / scale + bounds.x0, y / scale + bounds.y0,
                                                                       (x + w) / scale + bounds.x0, (y + h) / scale + bounds.y0],
                                 "confidence": float(word["conf"])})
        result = []
        for idx, (key, words) in enumerate(grouped.items()):
            box = bbox_union(words)
            result.append({"bbox": box, "text": " ".join(w["text"] for w in words),
                           "size": max(5, (box[3] - box[1]) * 0.85), "bold": False,
                           "origin": (key[:2], idx), "source": "ocr", "vertical": False,
                           "confidence": round(statistics.mean(w["confidence"] for w in words), 3),
                           "spans": words})
        return result, None if result else "OCR produced no text; scan text unresolved."
    except subprocess.TimeoutExpired:
        return [], "Tesseract exceeded its per-page timeout; scan text unresolved."
    except Exception:
        return [], "OCR failed; scan text unresolved."


def extract_page(page, input_path, password, number, args, seconds):
    import fitz
    page_started = time.monotonic()
    rect = page.rect
    unrotated = page.rect * page.derotation_matrix
    out = {"page": number, "width": unrotated.width, "height": unrotated.height, "rotation": page.rotation,
           "display_width": rect.width, "display_height": rect.height,
           "rotation_matrix": list(page.rotation_matrix),
           "coordinate_space": "unrotated page points, top-left origin", "blocks": [], "reading_order": [], "warnings": []}
    # Exclude binary image payloads from the extraction dictionary.
    flags = fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES
    data = page.get_text("dict", flags=flags, sort=False)
    lines, _ = text_lines(data)
    images = []
    try:
        for info in page.get_image_info():
            box = list(info["bbox"])
            if finite_box(box):
                images.append({"bbox": box, "kind": "image", "text": "", "source": "native", "confidence": None,
                               "style": {"pixel_width": info.get("width"), "pixel_height": info.get("height")}})
    except Exception:
        out["warnings"].append("Image geometry extraction failed.")
    unresolved = needs_ocr(lines, images, unrotated.width, unrotated.height)
    if args["ocr"] == "always" or (args["ocr"] == "auto" and unresolved):
        available = seconds - (time.monotonic() - page_started) - 2
        ocr, failure = (ocr_lines(page, args["ocr_lang"], min(40, available)) if available > 1
                        else ([], "Insufficient remaining time for bounded OCR; scan text unresolved."))
        if failure:
            out["warnings"].append(failure)
            out["incomplete"] = True
        else:
            # Keep source native text even in always mode. OCR duplicates link to
            # retained native lines instead of silently replacing their symbols.
            added = []
            duplicates = []
            for line in ocr:
                matching = [i for i, native in enumerate(lines) if overlap(line["bbox"], native["bbox"]) > 0.55]
                if matching:
                    duplicates.append({"text": line["text"], "bbox": line["bbox"], "source": "ocr",
                                       "confidence": line["confidence"], "native_line_indices": matching})
                else:
                    added.append(line)
            if duplicates:
                out["ocr_alternatives"] = duplicates
                out["native_lines"] = [{"text": i["text"], "bbox": i["bbox"]} for i in lines]
            if unresolved and not added and any("�" in i["text"] for i in lines):
                out["warnings"].append("Native replacement characters remain; consult OCR alternatives and page image.")
                out["incomplete"] = True
            lines += added
            if unresolved and len(re.sub(r"\s", "", "".join(i["text"] for i in ocr))) < 8:
                out["warnings"].append("OCR yielded little usable text; page requires visual review.")
                out["incomplete"] = True
            out["ocr_confidence_semantics"] = "Tesseract TSV raw word scores, 0..100; block arithmetic mean, not a probability."
    elif unresolved:
        out["warnings"].append("Little usable native text; OCR disabled and scan text unresolved.")
        out["incomplete"] = True
    tables = get_tables(page, input_path, password, number, out["warnings"])
    if any("failed" in w.lower() or "unavailable" in w.lower() or "unresolved" in w.lower() for w in out["warnings"]):
        out["incomplete"] = True
    blocks = group_lines(lines, unrotated.width)
    # IDs are assigned before table suppression, so links stay stable.
    for idx, block in enumerate(blocks + images, 1):
        block.update(id=f"p{number:04d}-b{idx:04d}", page=number)
    next_id = len(blocks) + len(images)
    for idx, table in enumerate(tables, 1):
        table.update(id=f"p{number:04d}-t{idx:04d}", page=number)
        tb = {"id": f"p{number:04d}-b{next_id + idx:04d}", "page": number,
              "bbox": table["bbox"], "kind": "table", "source": "native", "confidence": None,
              "text": "\n".join("\t".join(row) for row in table["rows"]), "cells": table["rows"],
              "table_id": table["id"], "source_block_ids": []}
        for block in blocks:
            if block["kind"] != "table" and not block.get("suppressed_from_body") and overlap(block["bbox"], table["bbox"]) > 0.8:
                block["suppressed_from_body"] = True
                block["table_id"] = table["id"]
                tb["source_block_ids"].append(block["id"])
        blocks.append(tb)
    out["blocks"] = blocks + images
    out["reading_order"] = [b["id"] for b in xy_order([b for b in out["blocks"] if not b.get("suppressed_from_body")], unrotated.width)]
    if any(b.get("style", {}).get("non_horizontal") for b in blocks):
        out["warnings"].append("Rotated/vertical text retained; reading order may require visual review.")
    # Grid-like drawing density without a detected table is deliberately not
    # converted into invented rows or inferred scientific structure.
    if not tables:
        try:
            if len(page.get_drawings()) > 35:
                out["warnings"].append("Dense vector layout may contain an unresolved table or diagram; raw text retained.")
        except Exception:
            pass
    return out, tables


def safe_pdf(path, password):
    import fitz
    doc = fitz.open(str(path))
    if not doc.is_pdf:
        doc.close()
        raise ValueError("Input is not a PDF.")
    if doc.needs_pass and (not password or not doc.authenticate(password)):
        doc.close()
        raise ValueError("PDF is encrypted; password environment variable is absent or authentication failed.")
    return doc


def worker(connection, input_path, password, args):
    """Persistent child; only bounded data travels through the pipe, not secrets."""
    try:
        if os.name != "nt":
            os.setsid()
        import fitz
        fitz.TOOLS.mupdf_display_errors(False)
        fitz.TOOLS.mupdf_display_warnings(False)
        doc = safe_pdf(input_path, password)
        connection.send(("opened", {"page_count": len(doc), "repaired": bool(doc.is_repaired)}))
        while True:
            command = connection.recv()
            if command[0] == "close":
                break
            _, number, seconds, render_target = command
            try:
                page = doc[number - 1]
                result, tables = extract_page(page, input_path, password, number, args, seconds)
                if render_target:
                    # PNG is source evidence; rectangles/IDs are a separate SVG
                    # overlay so original pixels remain inspectable.
                    scale = min(1.5, math.sqrt(12_000_000 / max(1, page.rect.width * page.rect.height)))
                    png = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).tobytes("png")
                    result["render"] = Path(render_target).name
                else:
                    png = None
                connection.send(("page", result, tables, png))
            except Exception as exc:
                # Third-party exception text can contain paths or document data;
                # never forward arbitrary text that might contain a password.
                connection.send(("page_error", number, type(exc).__name__))
        doc.close()
    except (EOFError, BrokenPipeError):
        pass
    except ValueError as exc:
        connection.send(("error", str(exc)))
    except ImportError:
        connection.send(("error", "PyMuPDF (fitz) is required; install it in this Python environment."))
    except Exception as exc:
        connection.send(("error", "PDF open/extraction failed (" + type(exc).__name__ + ")."))
    finally:
        connection.close()


def parse_pages(spec, total):
    if not spec:
        return list(range(1, total + 1))
    result = set()
    for token in spec.split(","):
        match = re.fullmatch(r"\s*(\d+)(?:\s*-\s*(\d+))?\s*", token)
        if not match:
            raise ValueError("Page selection must use physical page numbers, e.g. 1-5,8.")
        first, last = int(match[1]), int(match[2] or match[1])
        if first < 1 or last < first or last > total:
            raise ValueError("Page selection is outside the PDF page range.")
        result.update(range(first, last + 1))
    return sorted(result)


def segregate_margins(document):
    groups = collections.defaultdict(list)
    for page in document["pages"]:
        # Coordinates of native blocks are unrotated even on landscape display.
        height = page.get("unrotated_height", page["height"])
        for block in page["blocks"]:
            if block["kind"] in ("image", "table") or block.get("suppressed_from_body"):
                continue
            text = normalized(block["text"])
            if not text or len(text) > 220:
                continue
            x0, y0, x1, y1 = block["bbox"]
            margin = "header" if y1 < height * 0.09 else "footer" if y0 > height * 0.91 else None
            if margin:
                key = re.sub(r"\d+", "#", text.casefold())
                groups[(margin, key)].append(block)
    for (kind, _), blocks in groups.items():
        if len({b["page"] for b in blocks}) >= 2:
            for block in blocks:
                if block["kind"] not in ("header", "footer"):
                    block["original_kind"] = block["kind"]
                block["kind"] = kind
                block["repeated_margin"] = True
    document["sections"] = []
    for page in document["pages"]:
        lookup = {b["id"]: b for b in page["blocks"]}
        ids = page["reading_order"]
        page["reading_order"] = ([i for i in ids if lookup[i]["kind"] not in ("header", "footer")]
                                 + [i for i in ids if lookup[i]["kind"] in ("header", "footer")])
        for block in page["blocks"]:
            if block["kind"] != "heading" or block.get("suppressed_from_body"):
                continue
            title = normalized(block["text"])
            match = re.match(r"^(\d+(?:\.\d+)*)[.)]?\s", title)
            level = min(6, match[1].count(".") + 1) if match else 1
            document["sections"].append({"level": level, "title": title, "block_id": block["id"], "page": page["page"]})


def markdown(document):
    lines = ["# PDF evidence extraction", "", f"Status: **{document['status']}**", "",
             "Coordinates: PDF points, unrotated top-left origin. Block IDs refer to document.json.", ""]
    if document["warnings"]:
        lines += ["## Warnings", ""] + ["- " + w for w in document["warnings"]] + [""]
    if document["errors"]:
        lines += ["## Errors", ""] + ["- " + e for e in document["errors"]] + [""]
    for page in document["pages"]:
        lines += [f"## Page {page['page']}", ""]
        if page.get("render"):
            lines += [f"[Source page image]({page['render']})", ""]
        for warning in page["warnings"]:
            lines += ["> Warning: " + warning, ""]
        lookup = {b["id"]: b for b in page["blocks"]}
        margin_started = False
        for bid in page["reading_order"]:
            block = lookup[bid]
            if block["kind"] in ("header", "footer") and not margin_started:
                lines += ["### Repeated margins (retained)", ""]
                margin_started = True
            lines += [f"<!-- {bid}; {block['kind']}; source={block['source']} -->"]
            text = block["text"]
            if block["kind"] == "image":
                lines += [f"[Image region {bid}; bbox={block['bbox']}; see page evidence.]", ""]
            elif block["kind"] == "table":
                # Fence preserves ragged/merged cell structure and literal pipes.
                fence = "`" * max(3, max((len(m[0]) + 1 for m in re.finditer(r"`+", text)), default=3))
                lines += [fence + "text", text, fence, ""]
            elif block["kind"] == "heading":
                lines += ["### " + normalized(text), ""]
            else:
                lines += [text, ""]
    return "\n".join(lines)


def reject_symlink_chain(path):
    for part in (path, *path.parents):
        if part.is_symlink() or getattr(part, "is_junction", lambda: False)():
            raise ValueError("Symlink/junction paths are not accepted for input or output.")
        try:
            # Python 3.10 on Windows has no is_junction(). Reject reparse points.
            if part.exists() and getattr(part.lstat(), "st_file_attributes", 0) & 0x400:
                raise ValueError("Windows reparse-point paths are not accepted.")
        except OSError:
            raise ValueError("Cannot inspect path safely.") from None


class Outputs:
    """Reserve names exclusively and never adopt/overwrite existing artifacts."""
    def __init__(self, directory):
        self.directory = directory
        self.identities = {}
        for name in ("document.json", "document.md"):
            path = directory / name
            with path.open("x", encoding="utf-8"):
                pass
            stat = path.stat()
            self.identities[name] = (stat.st_dev, stat.st_ino)

    def write(self, name, text):
        reject_symlink_chain(self.directory)
        path = self.directory / name
        reject_symlink_chain(path)
        st = path.stat()
        if (st.st_dev, st.st_ino) != self.identities[name] or st.st_nlink > 1:
            raise ValueError("Output changed externally; refusing overwrite.")
        # Atomic replacement only of files reserved by this invocation.
        fd, tmp = tempfile.mkstemp(prefix=".evidence-", dir=self.directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(text)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, path)
            st = path.stat()
            self.identities[name] = (st.st_dev, st.st_ino)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def checkpoint(self, document, started):
        segregate_margins(document)
        document["provenance"]["elapsed_seconds"] = round(time.monotonic() - started, 3)
        self.write("document.json", json.dumps(document, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        self.write("document.md", markdown(document))


def render_overlay(page, directory):
    """Optional SVG with actual source PNG + transformed evidence rectangles."""
    import html
    import fitz
    width, height = page.get("display_width", page["width"]), page.get("display_height", page["height"])
    # page.rotation_matrix includes the required translation for 90/180/270.
    rotation = page.get("rotation_matrix", [1, 0, 0, 1, 0, 0])
    matrix = fitz.Matrix(*rotation)
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
           f'<image href="{html.escape(page["render"])}" width="{width}" height="{height}"/>']
    for block in page["blocks"]:
        r = fitz.Rect(block["bbox"]) * matrix
        svg += [f'<rect x="{r.x0}" y="{r.y0}" width="{max(0, r.width)}" height="{max(0, r.height)}" fill="none" stroke="#bc2020" stroke-width="0.6"/>',
                f'<text x="{r.x0}" y="{max(7, r.y0)}" font-size="6" fill="#bc2020">{html.escape(block["id"])}</text>']
    svg.append("</svg>")
    name = f"page-{page['page']:04d}-overlay.svg"
    with (directory / name).open("x", encoding="utf-8") as stream:
        stream.write("\n".join(svg))
    page["overlay"] = name


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", metavar="INPUT.pdf")
    ap.add_argument("--out", required=True, metavar="OUTPUT_DIR")
    ap.add_argument("--pages", help="Physical pages, e.g. 1-5,8; omitted pages make status partial")
    ap.add_argument("--ocr", choices=("auto", "never", "always"), default="auto")
    ap.add_argument("--ocr-lang", default="eng")
    ap.add_argument("--password-env", metavar="NAME", help="Read password from environment; value never recorded")
    ap.add_argument("--max-pages", type=int, default=0)
    ap.add_argument("--time-budget", type=float, default=180)
    ap.add_argument("--render-pages", help="Render selected physical pages as PNG plus evidence SVG")
    args = ap.parse_args(argv)
    started = time.monotonic()
    deadline = started + args.time_budget
    input_path = Path(os.path.abspath(args.input))
    directory = Path(os.path.abspath(args.out))
    doc = {"schema_version": "1.0", "input": {"path": str(input_path), "sha256": None, "page_count": None},
           "status": "partial", "pages": [], "sections": [], "tables": [], "warnings": ["Extraction in progress; checkpoint may be incomplete."],
           "errors": [], "provenance": {"parser": PARSER, "version": VERSION, "dependencies": {},
             "parameters": {k: v for k, v in vars(args).items() if k not in ("input", "out")}, "elapsed_seconds": 0}}
    outputs, process, connection = None, None, None
    try:
        if args.max_pages < 0 or not math.isfinite(args.time_budget) or args.time_budget <= 0:
            raise ValueError("max-pages must be nonnegative and time-budget must be finite and positive.")
        if not re.fullmatch(r"[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*", args.ocr_lang):
            raise ValueError("Invalid OCR language identifier.")
        reject_symlink_chain(directory)
        if directory == input_path or input_path in directory.parents:
            raise ValueError("Output must be a directory separate from the input PDF.")
        if directory.exists() and not directory.is_dir():
            raise ValueError("Output path is not a directory.")
        if directory.exists() and any((directory / name).exists() or (directory / name).is_symlink() for name in ("document.json", "document.md")):
            raise ValueError("Output manifest already exists; use a fresh output directory.")
        directory.mkdir(parents=True, exist_ok=True)
        outputs = Outputs(directory)
        outputs.checkpoint(doc, started)
        reject_symlink_chain(input_path)
        if not input_path.is_file():
            raise ValueError("Input must be a regular PDF file.")
        digest = hashlib.sha256()
        with input_path.open("rb") as stream:
            header = stream.read(1024)
            if b"%PDF-" not in header:
                raise ValueError("Input lacks a PDF signature in its first 1024 bytes.")
            digest.update(header)
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
                if time.monotonic() >= deadline:
                    raise TimeoutError("Time budget exhausted while hashing input.")
        doc["input"]["sha256"] = digest.hexdigest()
        for dependency in ("PyMuPDF", "pdfplumber"):
            try:
                doc["provenance"]["dependencies"][dependency] = importlib.metadata.version(dependency)
            except importlib.metadata.PackageNotFoundError:
                doc["provenance"]["dependencies"][dependency] = None
        doc["provenance"]["dependencies"]["tesseract"] = "system executable" if shutil.which("tesseract") else None
        password = os.environ.get(args.password_env, "") if args.password_env else ""
        context = mp.get_context("spawn")
        connection, child = context.Pipe()
        process = context.Process(target=worker, args=(child, str(input_path), password, vars(args)), daemon=True)
        process.start()
        child.close()
        password = None
        remaining = max(0, deadline - time.monotonic())
        if not connection.poll(remaining):
            raise TimeoutError("Time budget exhausted while opening PDF.")
        message = connection.recv()
        if message[0] == "error":
            raise ValueError(message[1])
        count = message[1]["page_count"]
        doc["input"]["page_count"] = count
        if message[1]["repaired"]:
            warn(doc, "PyMuPDF repaired a malformed PDF; verify extracted evidence visually.")
        selected = parse_pages(args.pages, count)
        render = set(parse_pages(args.render_pages, count)) if args.render_pages else set()
        if args.max_pages:
            selected = selected[:args.max_pages]
        doc["provenance"]["parameters"]["selected_pages"] = selected
        if len(selected) != count:
            warn(doc, "Some physical pages were skipped by --pages or --max-pages.")
        if render - set(selected):
            warn(doc, "Requested render pages outside selected pages were skipped.")
        if not count:
            raise ValueError("PDF has no pages.")
        outputs.checkpoint(doc, started)
        timed_out = False
        for number in selected:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            target = directory / f"page-{number:04d}.png" if number in render else None
            if target:
                overlay = directory / f"page-{number:04d}-overlay.svg"
                if target.exists() or target.is_symlink() or overlay.exists() or overlay.is_symlink():
                    raise ValueError("Requested evidence image/overlay already exists; refusing overwrite.")
            connection.send(("page", number, remaining, str(target) if target else None))
            if not connection.poll(max(0, deadline - time.monotonic())):
                timed_out = True
                break
            message = connection.recv()
            if message[0] == "page_error":
                doc["errors"].append(f"Page {number} extraction failed ({message[2]}); remaining pages attempted.")
                doc["pages"].append({"page": number, "width": 0, "height": 0, "blocks": [], "reading_order": [],
                                     "warnings": ["Page extraction failed; dimensions unavailable."], "incomplete": True})
            elif message[0] == "page":
                page, tables, png = message[1:]
                if page.get("render"):
                    try:
                        reject_symlink_chain(directory)
                        with target.open("xb") as stream:
                            stream.write(png)
                        render_overlay(page, directory)
                    except Exception:
                        page["warnings"].append("Evidence overlay generation failed; source PNG retained.")
                        page["incomplete"] = True
                doc["pages"].append(page)
                doc["tables"].extend(tables)
                print(f"Extracted page {number}/{count}", file=sys.stderr, flush=True)
            else:
                raise ValueError("PDF worker failed before completing a page.")
            outputs.checkpoint(doc, started)
        if timed_out:
            warn(doc, "Time budget exhausted; current/remaining pages were not completed.")
        doc["warnings"].remove("Extraction in progress; checkpoint may be incomplete.")
        incomplete = timed_out or len(selected) != count or len(doc["pages"]) != len(selected) or doc["errors"] or any(p.get("incomplete") for p in doc["pages"])
        doc["status"] = "partial" if incomplete else "success"
        if message[0] == "opened" and not doc["pages"]:
            doc["status"] = "partial"
        outputs.checkpoint(doc, started)
        if not timed_out:
            connection.send(("close",))
            process.join(timeout=0.3)
        return 2 if incomplete else 0
    except KeyboardInterrupt:
        doc["status"] = "partial" if doc["pages"] else "error"
        doc["errors"].append("Interrupted by user; completed page checkpoints retained.")
    except TimeoutError as exc:
        doc["status"] = "partial"
        doc["errors"].append(str(exc))
    except ValueError as exc:
        doc["status"] = "partial" if doc["pages"] else "error"
        doc["errors"].append(str(exc))
    except Exception as exc:
        doc["status"] = "partial" if doc["pages"] else "error"
        doc["errors"].append("Parser failed (" + type(exc).__name__ + "); arbitrary exception details withheld.")
    finally:
        if process is not None:
            if process.is_alive():
                # Stop the child process tree too, so an in-flight Tesseract
                # cannot outlive a budget-expired extraction worker.
                if os.name == "nt":
                    taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
                    try:
                        subprocess.run([str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                                       capture_output=True, timeout=2, check=False)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                else:
                    import signal
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        pass
                if process.is_alive():
                    process.terminate()
            process.join(timeout=2)
            if process.is_alive():
                process.kill()
                process.join(timeout=1)
        if connection:
            connection.close()
    if outputs:
        try:
            outputs.checkpoint(doc, started)
        except Exception:
            print("Cannot update output manifests safely; last checkpoint retained.", file=sys.stderr)
    for error in doc["errors"]:
        print(error, file=sys.stderr)
    return 2 if doc["status"] == "partial" else 1


if __name__ == "__main__":
    mp.freeze_support()
    sys.exit(main())
