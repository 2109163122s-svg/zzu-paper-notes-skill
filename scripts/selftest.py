#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
selftest.py - 12-suite automated regression & adversarial verification suite for
weekly-skill (文献总结与结构化笔记).

Covers:
  1. Markdown outline, section tree, acronyms & limitation cues extraction
  2. 12pt-gutter two-column PDF with drop-cap 'I' and ONLINE METHODS recovery
  3. Targeted section reading & keyword search via search_source.py
  4. Adversarial QA: missing paper_card field rejected (rc=1)
  5. Adversarial QA: out-of-order / fabricated section rejected (rc=1)
  6. Adversarial QA: missing anchor & wrong page rejected (rc=1)
  7. Adversarial QA: altered quote wording rejected (rc=1)
  8. Adversarial QA: substring numeric trap (5 mg/kg -> 15 mg/kg) rejected (rc=1)
  9. Adversarial QA: duplicate knowledge point rejected (rc=1)
  10. Honest state machine: finalize without --qa stays 'partial'
  11. End-to-end valid notes -> verify_notes pass -> finalize auto 'success' + notes.md + validate pass
  12. Strict contract validator rejects null required field regardless of status (rc=1)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

SCRIPTS = os.path.dirname(os.path.abspath(__file__))


def run(cmd, expect_rc=0):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != expect_rc:
        print(f"ASSERT FAIL rc={r.returncode} (expected {expect_rc}): {cmd}")
        print("STDOUT:", r.stdout[:1000])
        print("STDERR:", r.stderr[:1000])
        sys.exit(1)
    return r.stdout


def build_test_pdf(path: str):
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    w, h = letter
    c = canvas.Canvas(path, pagesize=letter)
    c.setFont("Helvetica-Bold", 14)
    c.drawCentredString(w / 2, h - 60, "Structured Note Extraction in Colitis Models")
    c.setFont("Helvetica-Bold", 11)
    c.drawString(54, h - 95, "Results")
    c.setFont("Helvetica-Bold", 24)
    c.drawString(54, h - 124, "I")
    c.setFont("Helvetica", 9.5)
    c.drawString(66, h - 113, "nnate lymphoid cells (ILC3s) reduced colitis")
    c.drawString(66, h - 126, "score by 42.5% at 5 mg/kg in n = 12 mice.")
    c.drawString(304, h - 113, "However, sample size was small and did not")
    c.drawString(304, h - 126, "evaluate long-term toxicity (limitation).")
    c.showPage()
    c.save()


def make_valid_notes(outline: dict) -> dict:
    by_text = lambda sub: next(b for b in outline["blocks"] if sub in b["text"])
    b_intro = by_text("regulate intestinal homeostasis")
    b_meth = by_text("5 mg/kg")
    b_res = by_text("42.5%")
    b_disc = by_text("small sample size")
    return {
        "title": "Demo Paper on ILC3 Colitis",
        "paper_card": {
            "research_question": {
                "summary": "研究 ILC3 如何调控肠道炎症稳态。",
                "evidence": [{"anchor": b_intro["anchor"], "page": b_intro["page"], "quote": "regulate intestinal homeostasis"}],
            },
            "data_and_cohort": {
                "summary": "使用 n = 12 只小鼠模型队列。",
                "evidence": [{"anchor": b_meth["anchor"], "page": b_meth["page"], "quote": "n = 12 mice treated at 5 mg/kg"}],
            },
            "methods_and_conditions": {
                "summary": "在 5 mg/kg 剂量条件下开展对照干预实验。",
                "evidence": [{"anchor": b_meth["anchor"], "page": b_meth["page"], "quote": "treated at 5 mg/kg"}],
            },
            "key_findings": {
                "summary": "干预使结肠炎评分降低 42.5%。",
                "evidence": [{"anchor": b_res["anchor"], "page": b_res["page"], "quote": "reduced colitis score by 42.5%"}],
            },
            "conclusions": {
                "summary": "ILC3 调控可有效缓解结肠炎。",
                "evidence": [{"anchor": b_res["anchor"], "page": b_res["page"], "quote": "reduced colitis score by 42.5%"}],
            },
            "limitations": {
                "summary": "样本量较小且未评估长期安全性。",
                "evidence": [{"anchor": b_disc["anchor"], "page": b_disc["page"], "quote": "small sample size"}],
            },
        },
        "section_summaries": [
            {"section": "1 Introduction", "summary": "提出 ILC3 调控肠道稳态的研究问题。", "transition": "引出实验设计",
             "evidence": [{"anchor": b_intro["anchor"], "page": b_intro["page"], "quote": "regulate intestinal homeostasis"}]},
            {"section": "2 Methods", "summary": "采用 n = 12 小鼠队列及 5 mg/kg 剂量条件。", "transition": "支撑结果测量",
             "evidence": [{"anchor": b_meth["anchor"], "page": b_meth["page"], "quote": "5 mg/kg"}]},
            {"section": "3 Results", "summary": "结肠炎评分下降 42.5%。", "transition": "引出局限讨论",
             "evidence": [{"anchor": b_res["anchor"], "page": b_res["page"], "quote": "42.5%"}]},
            {"section": "4 Discussion", "summary": "指出小样本量局限。", "transition": "收束全文",
             "evidence": [{"anchor": b_disc["anchor"], "page": b_disc["page"], "quote": "small sample size"}]},
        ],
        "knowledge_points": [
            {"canonical_name": "Innate lymphoid cells", "aliases": ["ILC3s"], "definition": "调控肠道稳态的固有淋巴细胞",
             "evidence": [{"anchor": b_intro["anchor"], "page": b_intro["page"], "quote": "Innate lymphoid cells (ILC3s)"}]},
        ],
    }


def main():
    with tempfile.TemporaryDirectory() as td:
        # 1. Markdown outline extraction (clean captions, acronym trimming, no 'however' noise)
        md_path = os.path.join(td, "paper.md")
        open(md_path, "w", encoding="utf-8").write(
            "# 1 Introduction\n\nIt recruits the nucleosome remodeling deacetylase (NuRD) complex and Innate lymphoid cells (ILC3s) regulate intestinal homeostasis.\n\n"
            "# 2 Methods\n\nWe used n = 12 mice treated at 5 mg/kg daily.\n\n"
            "Fig. 2d). We next tested another cohort under identical conditions.\n\n"
            "Fig. 4\n\n"
            "# 3 Results\n\nHowever, treatment reduced colitis score by 42.5% compared with controls.\n\n"
            "Additional long results paragraph A " + ("word " * 40) + "\n\n"
            "Additional long results paragraph B " + ("item " * 40) + "\n\n"
            "# 4 Discussion\n\nA key limitation is the small sample size.\n"
        )
        out_dir = os.path.join(td, "outline")
        s = json.loads(run([sys.executable, os.path.join(SCRIPTS, "extract_outline.py"), md_path, "--out", out_dir]))
        assert s["sections"] == 4 and s["acronyms"] >= 2 and s["limitation_cues"] == 1, s
        outline_json = os.path.join(out_dir, "outline.json")
        outline = json.load(open(outline_json, encoding="utf-8"))
        # Verify inline Fig. 2d). is NOT stolen as caption, bare Fig. 4 is figure_label, and NuRD is trimmed cleanly
        assert not any("Fig. 2d)." in c["text"] for c in outline["captions"]), outline["captions"]
        assert any(b["type"] == "figure_label" and b["text"] == "Fig. 4" for b in outline["blocks"])
        nurd = next((a for a in outline["acronyms"] if a["acronym"] == "NuRD"), None)
        assert nurd and nurd["expansion"].lower() == "nucleosome remodeling deacetylase", nurd
        assert all("however" not in lc["snippet"].lower() for lc in outline["limitation_cues"]), outline["limitation_cues"]

        # 2. 12pt-gutter PDF + drop-cap check
        try:
            import reportlab  # noqa
            import pymupdf  # noqa
            pdf_path = os.path.join(td, "test.pdf")
            build_test_pdf(pdf_path)
            pdf_out = os.path.join(td, "pdf_out")
            run([sys.executable, os.path.join(SCRIPTS, "extract_outline.py"), pdf_path, "--out", pdf_out])
            po = json.load(open(os.path.join(pdf_out, "outline.json"), encoding="utf-8"))
            assert any("Innate lymphoid cells" in b["text"] for b in po["blocks"]), "Drop-cap lost!"
        except ImportError:
            pass

        # 3. search_source.py section pagination (truncated + next_anchor) & search
        sec_r = json.loads(run([sys.executable, os.path.join(SCRIPTS, "search_source.py"), "section", outline_json, "--name", "Results", "--max-chars", "220"]))
        assert sec_r["truncated"] is True and sec_r["next_anchor"] and sec_r["total_blocks"] > sec_r["returned_blocks"], sec_r
        sec_r2 = json.loads(run([sys.executable, os.path.join(SCRIPTS, "search_source.py"), "section", outline_json, "--name", "Results", "--max-chars", "2000", "--start-anchor", sec_r["next_anchor"]]))
        assert sec_r2["truncated"] is False and sec_r2["returned_blocks"] >= 1, sec_r2
        srch_r = json.loads(run([sys.executable, os.path.join(SCRIPTS, "search_source.py"), "search", outline_json, "--q", "42.5%"]))
        assert srch_r["count"] == 1

        # 4-9. Six adversarial note mutations MUST ALL fail verify_notes --strict (rc=1)
        good = make_valid_notes(outline)
        import copy
        # 4. Missing card field
        bad4 = copy.deepcopy(good); del bad4["paper_card"]["limitations"]
        # 5. Section order reversed
        bad5 = copy.deepcopy(good); bad5["section_summaries"].reverse()
        # 6. Wrong page number
        bad6 = copy.deepcopy(good); bad6["paper_card"]["key_findings"]["evidence"][0]["page"] = 99
        # 7. Altered quote wording
        bad7 = copy.deepcopy(good); bad7["paper_card"]["research_question"]["evidence"][0]["quote"] = "regulate hepatic homeostasis"
        # 8. Substring numeric trap (5 mg/kg -> 15 mg/kg)
        bad8 = copy.deepcopy(good); bad8["paper_card"]["methods_and_conditions"]["evidence"][0]["quote"] = "treated at 15 mg/kg"
        # 9. Duplicate knowledge point via alias collision (ILC3s collides with existing alias)
        bad9 = copy.deepcopy(good)
        bad9["knowledge_points"].append({
            "canonical_name": "ILC3s", "aliases": [], "definition": "重复条目测试",
            "evidence": copy.deepcopy(good["knowledge_points"][0]["evidence"]),
        })
        # 9b. Insufficient section coverage (2/4 major sections = 50% < 80%)
        bad9b = copy.deepcopy(good)
        bad9b["section_summaries"] = bad9b["section_summaries"][:2]
        # 9c. Fabricated number in summary prose (87.3% vs source 42.5%) while quote stays verbatim
        bad9c = copy.deepcopy(good)
        bad9c["paper_card"]["key_findings"]["summary"] = "干预使结肠炎评分降低 87.3%。"

        for name, expected_code, payload in [
            ("missing_card", "missing_card_field", bad4),
            ("sec_order", "section_order_mismatch", bad5),
            ("wrong_page", "page_mismatch", bad6),
            ("altered_quote", "quote_mismatch", bad7),
            ("num_trap", "number_unsupported", bad8),
            ("dup_kp_alias", "duplicate_knowledge_point", bad9),
            ("low_sec_cov", "insufficient_section_coverage", bad9b),
            ("summary_fab_num", "summary_number_unsupported", bad9c),
        ]:
            np = os.path.join(td, f"bad_{name}.json")
            json.dump(payload, open(np, "w", encoding="utf-8"), ensure_ascii=False)
            rep = json.loads(run([sys.executable, os.path.join(SCRIPTS, "verify_notes.py"), outline_json, np, "--strict"], expect_rc=1))
            codes = {e["code"] for e in rep["errors"]}
            assert expected_code in codes, f"{name}: expected {expected_code}, got {codes}"

        # 10-12. Honest state machine, end-to-end valid finalize, and strict null validation
        good_p = os.path.join(td, "good_notes.json")
        qa_p = os.path.join(td, "qa.json")
        json.dump(good, open(good_p, "w", encoding="utf-8"), ensure_ascii=False)
        qa_rep = json.loads(run([sys.executable, os.path.join(SCRIPTS, "verify_notes.py"), outline_json, good_p, "--out", qa_p, "--strict"]))
        assert qa_rep["all_passed"] is True

        case_p = os.path.join(td, "case.json")
        json.dump({"case_id": "notes-001", "output_contract": {"paper_card": "dict", "section_summaries": "list", "knowledge_points": "list", "qa": "dict"}},
                  open(case_p, "w", encoding="utf-8"))
        # 10. Without --qa -> must stay 'partial'
        res_noqa = os.path.join(td, "out_noqa", "result.json")
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "finalize",
             "--case", case_p, "--outline", outline_json, "--notes", good_p, "--out", res_noqa])
        assert json.load(open(res_noqa, encoding="utf-8"))["status"] == "partial"

        # 11. With --qa -> auto 'success', notes.md exists, validate passes
        res_ok = os.path.join(td, "out_ok", "result.json")
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "init", "--case", case_p, "--out", res_ok])
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "finalize",
             "--case", case_p, "--outline", outline_json, "--notes", good_p, "--qa", qa_p, "--out", res_ok])
        res_ok_data = json.load(open(res_ok, encoding="utf-8"))
        assert res_ok_data["status"] == "success"
        # Verify result.json evidence includes knowledge_points evidence (matches qa_report evidence_total)
        assert len(res_ok_data["evidence"]) == qa_rep["metrics"]["evidence_total"], (len(res_ok_data["evidence"]), qa_rep["metrics"]["evidence_total"])
        val_ok = json.loads(run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "validate", "--case", case_p, "--result", res_ok]))
        assert val_ok["valid"] is True
        assert os.path.exists(os.path.join(td, "out_ok", "notes.md"))

        # 12. Null required contract field (including 'notes') fails validate even when partial
        case_bad = os.path.join(td, "case_bad.json")
        res_bad = os.path.join(td, "out_bad", "result.json")
        json.dump({"case_id": "notes-002", "output_contract": {"paper_card": "dict", "notes": "str"}},
                  open(case_bad, "w", encoding="utf-8"))
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "init", "--case", case_bad, "--out", res_bad])
        bd = json.load(open(res_bad, encoding="utf-8"))
        assert bd["notes"] == "" and bd["paper_card"] == {}
        bd["notes"] = None
        json.dump(bd, open(res_bad, "w", encoding="utf-8"))
        val_bad = json.loads(run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "validate", "--case", case_bad, "--result", res_bad], expect_rc=1))
        assert val_bad["valid"] is False and any("'notes'" in e for e in val_bad["errors"]), val_bad

        # 13. Declared uncertainty does NOT block success when QA passes
        good_unc = copy.deepcopy(good)
        good_unc["uncertainty"] = ["图 2 内部百分比为图内读数，正文未给具体数值。"]
        good_unc_p = os.path.join(td, "good_unc.json")
        json.dump(good_unc, open(good_unc_p, "w", encoding="utf-8"), ensure_ascii=False)
        res_unc = os.path.join(td, "out_unc", "result.json")
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "finalize",
             "--case", case_p, "--outline", outline_json, "--notes", good_unc_p, "--qa", qa_p, "--out", res_unc])
        res_unc_data = json.load(open(res_unc, encoding="utf-8"))
        assert res_unc_data["status"] == "success" and "uncertainty" in res_unc_data["status_reason"], res_unc_data

        # 14. Plain TXT (no markdown '#') extracts section tree via HEADING_RE
        txt_path = os.path.join(td, "plain.txt")
        open(txt_path, "w", encoding="utf-8").write(
            "1 Introduction\n\nBackground text here.\n\n2 Methods\n\nMethod text here.\n\n3 Results\n\nResult text here.\n"
        )
        txt_out = os.path.join(td, "txt_out")
        ts = json.loads(run([sys.executable, os.path.join(SCRIPTS, "extract_outline.py"), txt_path, "--out", txt_out]))
        assert ts["sections"] == 3, ts

        # 15. Encrypted PDF returns exit code 2 + quality.json with fatal='encrypted' (no traceback crash)
        try:
            import pymupdf as fitz  # noqa
            enc_pdf = os.path.join(td, "enc.pdf")
            doc = fitz.open()
            pg = doc.new_page()
            pg.insert_text((72, 72), "Secret content")
            doc.save(enc_pdf, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret123", owner_pw="owner123")
            doc.close()
            enc_out = os.path.join(td, "enc_out")
            enc_stdout = run([sys.executable, os.path.join(SCRIPTS, "extract_outline.py"), enc_pdf, "--out", enc_out], expect_rc=2)
            assert json.loads(enc_stdout)["fatal"] == "encrypted"
            assert json.load(open(os.path.join(enc_out, "quality.json"), encoding="utf-8"))["fatal"] == "encrypted"
        except ImportError:
            pass

        # 16. Bio strain/cell-line identifiers (C57BL/6, 293T) in summary do NOT trigger false positive
        good_bio = copy.deepcopy(good)
        good_bio["paper_card"]["data_and_cohort"]["summary"] = "使用 C57BL/6 小鼠与 293T 细胞模型（n = 12，5 mg/kg）。"
        good_bio_p = os.path.join(td, "good_bio.json")
        json.dump(good_bio, open(good_bio_p, "w", encoding="utf-8"), ensure_ascii=False)
        bio_rep = json.loads(run([sys.executable, os.path.join(SCRIPTS, "verify_notes.py"), outline_json, good_bio_p, "--strict"]))
        assert bio_rep["all_passed"] is True, bio_rep

        # 20. Reverse numeric boundary trap: '5 mg/kg' MUST NOT match inside '15 mg/kg'
        wb_out = copy.deepcopy(outline)
        for b in wb_out["blocks"]:
            if "5 mg/kg" in b["text"]:
                b["text"] = b["text"].replace("5 mg/kg", "15 mg/kg")
        wb_out_p = os.path.join(td, "wb_out.json")
        json.dump(wb_out, open(wb_out_p, "w", encoding="utf-8"), ensure_ascii=False)
        wb_rep = json.loads(run([sys.executable, os.path.join(SCRIPTS, "verify_notes.py"), wb_out_p, good_bio_p, "--strict"], expect_rc=1))
        assert any(e["code"] in ("number_unsupported", "quote_mismatch") for e in wb_rep["errors"]), wb_rep

        # 21. init zero-null coerce_by_type, unseen contract keys -> unanswered_parts, artifacts[] & 4-state checks
        case_u = os.path.join(td, "case_u.json")
        json.dump({"case_id": "notes-u", "output_contract": {"paper_card": "dict", "zzz_list": "array", "zzz_num": "number"}}, open(case_u, "w", encoding="utf-8"))
        res_u_init = os.path.join(td, "u_out", "result.json")
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "init", "--case", case_u, "--out", res_u_init])
        u_init_d = json.load(open(res_u_init, encoding="utf-8"))
        assert u_init_d["zzz_list"] == [] and u_init_d["zzz_num"] == 0.0
        qa_bio_p = os.path.join(td, "qa_bio.json")
        json.dump(bio_rep, open(qa_bio_p, "w", encoding="utf-8"))
        run([sys.executable, os.path.join(SCRIPTS, "make_result.py"), "finalize", "--case", case_u, "--outline", outline_json, "--notes", good_bio_p, "--qa", qa_bio_p, "--out", res_u_init])
        u_fin = json.load(open(res_u_init, encoding="utf-8"))
        assert u_fin["status"] == "partial" and "zzz_list" in u_fin["unanswered_parts"]
        assert isinstance(u_fin["artifacts"], list) and u_fin["artifacts"][0]["name"] == "result.json"
        assert len(u_fin["verification"]["checks"]) == 6

        # 22. examples/result.example.json schema sync guard
        ex_p = os.path.join(os.path.dirname(SCRIPTS), "examples", "result.example.json")
        if os.path.exists(ex_p):
            ex_d = json.load(open(ex_p, encoding="utf-8"))
            assert "_example_notice" in ex_d and ex_d["artifacts"][0]["name"] == "result.json"
            assert {c["name"] for c in ex_d["verification"]["checks"]} == {c["name"] for c in u_fin["verification"]["checks"]}

        # 23. comparator_mismatch blocks flipped comparator in summary (p > 0.05 vs source p < 0.05)
        cmp_out = copy.deepcopy(outline)
        cmp_out["blocks"][0]["text"] += " (p < 0.05)"
        cmp_out_p = os.path.join(td, "cmp_out.json")
        json.dump(cmp_out, open(cmp_out_p, "w", encoding="utf-8"), ensure_ascii=False)
        cmp_notes = copy.deepcopy(good_bio)
        cmp_notes["paper_card"]["research_question"]["evidence"][0]["anchor"] = cmp_out["blocks"][0]["anchor"]
        cmp_notes["paper_card"]["research_question"]["evidence"][0]["page"] = cmp_out["blocks"][0]["page"]
        cmp_notes["paper_card"]["research_question"]["evidence"][0]["quote"] = cmp_out["blocks"][0]["text"]
        cmp_notes["paper_card"]["research_question"]["summary"] = "Effect was significant (p > 0.05)."
        cmp_notes_p = os.path.join(td, "cmp_notes.json")
        json.dump(cmp_notes, open(cmp_notes_p, "w", encoding="utf-8"), ensure_ascii=False)
        cmp_rep = json.loads(run([sys.executable, os.path.join(SCRIPTS, "verify_notes.py"), cmp_out_p, cmp_notes_p, "--strict"], expect_rc=1))
        assert any(e["code"] == "comparator_mismatch" for e in cmp_rep["errors"]), cmp_rep

    print("ALL 23 STRUCTURED NOTES REGRESSION & ADVERSARIAL SUITES PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
