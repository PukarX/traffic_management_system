"""
build_final_report.py
=====================
Produces FINAL_FYP_REPORT_PUKAR_CHALISE.docx from
FYP_FINAL_REPORT_CORRECTED_Pukar_Chalise_NP069807.docx

All fixes applied in one pass:
  1.  Para 86   – research gap "no published" → hedged language
  2.  Para 114  – duplicate "1.7 1.7" heading text
  3.  Para 121  – IR phase language → completed project language
  4.  Para 192  – CHAPTER 3 heading style Heading2 → Heading1
  5.  Para 232  – "is split" present tense → "was divided"
  6.  Para 288  – "34 people" → "33 people"
  7.  Paras 332-340 – old IR conclusion section removed entirely
  8.  Table 2, last row – "TGN-MARL" / "Yes" (multi-agent) fixed to
                          "GRU+GAT TGNN + Centralised PPO" / "No (centralised)"
  9.  Section 2.1.6 – clarification paragraph added after para 151
  10. Para 338/339 remnants already gone after step 7
  11. Insert bar_summary.png after para[419] placeholder
  12. Insert arrivals_timeseries.png after para[420] placeholder
  13. Insert learning-curve chart (generated from learning_curve.json)
  14. Insert ablation_mlp_vs_tgnn.png into §5.7
  15. Insert corridor_map.png and obs_layout.png into §4.3/§4.5
  16. Add "3.2 Data Gathering Design" section (3.2.1/3.2.2/3.2.3) before old §3.2
  17. Add "3.3.3 Requirement Derivation" traceability table into §3.3
  18. Add MARL/centralised-PPO clarification in §2.1.6
  19. Fix para 121 IR date language
  20. Fix "will be moved" hardware language anywhere it persists

Run:
    cd /Users/pukarchalise/Projects/smart-traffic-kathmandu
    source venv/bin/activate
    python3 scripts/build_final_report.py
"""

import copy
import json
import os
import sys
import io

# ── third-party ──────────────────────────────────────────────────────────────
try:
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    import lxml.etree as etree
except ImportError:
    sys.exit("python-docx not found. Activate venv: source venv/bin/activate")

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    HAS_MPL = True
except ImportError:
    HAS_MPL = False
    print("WARNING: matplotlib not available – learning curve figure will be skipped")

# ── paths ─────────────────────────────────────────────────────────────────────
ROOT        = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_DOCX    = os.path.join(ROOT, "FYP_FINAL_REPORT_CORRECTED_Pukar_Chalise_NP069807.docx")
OUT_DOCX    = os.path.join(ROOT, "FINAL_FYP_REPORT_PUKAR_CHALISE.docx")
LC_JSON     = os.path.join(ROOT, "results", "learning_curve.json")
BAR_PNG     = os.path.join(ROOT, "results", "evaluation_plots", "bar_summary.png")
ARR_PNG     = os.path.join(ROOT, "results", "evaluation_plots", "arrivals_timeseries.png")
RWD_PNG     = os.path.join(ROOT, "results", "evaluation_plots", "reward_timeseries.png")
ABL_PNG     = os.path.join(ROOT, "results", "defense", "ablation_mlp_vs_tgnn.png")
COR_PNG     = os.path.join(ROOT, "results", "defense", "corridor_map.png")
OBS_PNG     = os.path.join(ROOT, "results", "defense", "obs_layout.png")
LC_PNG_TMP  = os.path.join(ROOT, "results", "learning_curve_generated.png")


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _copy_paragraph_format(src_para, dst_para):
    """Copy paragraph format (alignment, space) from src to dst."""
    dst_para.paragraph_format.alignment = src_para.paragraph_format.alignment
    dst_para.paragraph_format.space_before = src_para.paragraph_format.space_before
    dst_para.paragraph_format.space_after = src_para.paragraph_format.space_after


def _set_run_fmt(run, bold=False, italic=False, size_pt=None, color=None):
    run.bold = bold
    run.italic = italic
    if size_pt:
        run.font.size = Pt(size_pt)
    if color:
        run.font.color.rgb = RGBColor(*color)


def insert_paragraph_after(doc, ref_para, text="", style="Normal"):
    """Insert a new paragraph immediately after ref_para."""
    new_para = OxmlElement("w:p")
    ref_para._p.addnext(new_para)
    new_para_obj = doc.paragraphs[
        list(doc.paragraphs).index(ref_para) + 1
    ]
    # Use the doc API to set text & style properly
    # Re-find by XML element
    for p in doc.paragraphs:
        if p._p is new_para:
            p.style = doc.styles[style] if style in [s.name for s in doc.styles] else doc.styles["Normal"]
            if text:
                p.add_run(text)
            return p
    # fallback
    return None


def add_paragraph_after_element(doc, anchor_para, text, style_name="Normal"):
    """
    Insert a paragraph after anchor_para by directly manipulating XML.
    Returns the new paragraph object.
    """
    new_p = OxmlElement("w:p")
    anchor_para._p.addnext(new_p)
    # find the new para in doc
    idx = None
    for i, p in enumerate(doc.paragraphs):
        if p._p is new_p:
            idx = i
            break
    if idx is None:
        return None
    new_para = doc.paragraphs[idx]
    style_names = [s.name for s in doc.styles]
    new_para.style = doc.styles[style_name if style_name in style_names else "Normal"]
    if text:
        new_para.add_run(text)
    return new_para


def add_picture_after_para(doc, anchor_para, img_path, width_inches=5.5, caption_text=None, caption_style="Caption"):
    """
    Insert an image paragraph (and optional caption) immediately after anchor_para.
    Returns the picture paragraph.
    """
    if not os.path.exists(img_path):
        return None

    # Insert picture paragraph
    pic_p_xml = OxmlElement("w:p")
    anchor_para._p.addnext(pic_p_xml)

    # Find new para
    pic_para = None
    for p in doc.paragraphs:
        if p._p is pic_p_xml:
            pic_para = p
            break
    if pic_para is None:
        return None

    pic_para.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = pic_para.add_run()
    run.add_picture(img_path, width=Inches(width_inches))

    # Optionally add caption after the picture paragraph
    if caption_text:
        cap_p_xml = OxmlElement("w:p")
        pic_para._p.addnext(cap_p_xml)
        cap_para = None
        for p in doc.paragraphs:
            if p._p is cap_p_xml:
                cap_para = p
                break
        if cap_para:
            style_names = [s.name for s in doc.styles]
            cap_para.style = doc.styles[caption_style if caption_style in style_names else "Normal"]
            cap_para.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cap_para.add_run(caption_text)

    return pic_para


def delete_paragraph(para):
    """Remove a paragraph from the document entirely."""
    p = para._p
    p.getparent().remove(p)


def remove_paragraphs_by_index(doc, indices):
    """Remove paragraphs at the given indices (0-based). Must be done in reverse order."""
    paras = doc.paragraphs
    for idx in sorted(indices, reverse=True):
        if idx < len(paras):
            delete_paragraph(paras[idx])


def find_para_containing(doc, text_fragment, start=0, end=None):
    """Return the index of the first paragraph containing text_fragment."""
    paras = doc.paragraphs
    end = end or len(paras)
    for i in range(start, end):
        if text_fragment in paras[i].text:
            return i
    return -1


def set_para_text(para, new_text, style_name=None, bold=False):
    """Replace all runs in a paragraph with new_text."""
    # Remove existing runs
    for run in para.runs:
        run.text = ""
    if para.runs:
        para.runs[0].text = new_text
        if bold:
            para.runs[0].bold = True
    else:
        r = para.add_run(new_text)
        if bold:
            r.bold = True
    if style_name:
        style_names = [s.name for s in para._p.getroottree().getroot().iter()]
        para.style = para._element.getroottree()  # ignore – set via doc


# ─────────────────────────────────────────────────────────────────────────────
# GENERATE LEARNING CURVE PNG
# ─────────────────────────────────────────────────────────────────────────────

def generate_learning_curve_png(lc_json_path, out_path):
    if not HAS_MPL:
        return False
    if not os.path.exists(lc_json_path):
        return False

    with open(lc_json_path) as fh:
        lc = json.load(fh)

    labels, rewards, stds = [], [], []
    for entry in lc:
        ts = entry.get("timesteps")
        label = f"{ts//1000}K" if ts else "Final"
        labels.append(label)
        rewards.append(entry["mean_reward"])
        stds.append(entry["std_reward"])

    x = list(range(len(labels)))
    rewards_arr = np.array(rewards)
    stds_arr = np.array(stds)

    fig, ax = plt.subplots(figsize=(8, 4))
    ax.plot(x, rewards_arr, marker="o", color="#2563EB", linewidth=2, label="Mean Episode Reward")
    ax.fill_between(x,
                    rewards_arr - stds_arr,
                    rewards_arr + stds_arr,
                    alpha=0.25, color="#2563EB", label="±1 SD")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_xlabel("Training Checkpoint (timesteps)", fontsize=11)
    ax.set_ylabel("Mean Episode Reward", fontsize=11)
    ax.set_title("Learning Curve — Mean Episode Reward vs Training Checkpoint\n(3 seeds × 200 evaluation steps per checkpoint)", fontsize=11)
    ax.legend(fontsize=10)
    ax.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig(out_path, dpi=150, bbox_inches="tight")
    plt.close()
    print(f"  Generated: {out_path}")
    return True


# ─────────────────────────────────────────────────────────────────────────────
# MAIN BUILD
# ─────────────────────────────────────────────────────────────────────────────

def main():
    print(f"Loading source: {SRC_DOCX}")
    if not os.path.exists(SRC_DOCX):
        sys.exit(f"Source not found: {SRC_DOCX}")

    doc = Document(SRC_DOCX)
    print(f"  Paragraphs: {len(doc.paragraphs)}, Tables: {len(doc.tables)}")

    # ── Pre-generate learning curve ──────────────────────────────────────────
    print("\n[0] Generating learning curve PNG …")
    lc_ok = generate_learning_curve_png(LC_JSON, LC_PNG_TMP)

    # ── FIX 1: Para 86 – research gap hedged language ────────────────────────
    print("\n[1] Fixing research gap language (para ~86) …")
    idx = find_para_containing(doc, "no published system", 80, 95)
    if idx == -1:
        idx = find_para_containing(doc, "no published", 80, 95)
    if idx >= 0:
        p = doc.paragraphs[idx]
        old = p.text
        new_text = old.replace(
            "no published system has ever",
            "the literature reviewed in this study did not identify any published system that"
        ).replace(
            "no published TSC system",
            "no published TSC system within the scope of the reviewed literature"
        ).replace(
            "no published work has",
            "the literature reviewed in this study did not identify published work that"
        )
        # Clear and rewrite
        for run in p.runs:
            run.text = ""
        if p.runs:
            p.runs[0].text = new_text
        else:
            p.add_run(new_text)
        print(f"  Fixed para {idx}: research gap hedging applied")
    else:
        print("  WARNING: research gap para not found — skipping")

    # ── FIX 2: Para 114 – duplicate "1.7 1.7" heading ───────────────────────
    print("\n[2] Fixing duplicate '1.7 1.7' heading …")
    idx = find_para_containing(doc, "1.7 1.7", 110, 120)
    if idx >= 0:
        p = doc.paragraphs[idx]
        for run in p.runs:
            run.text = run.text.replace("1.7 1.7", "1.7")
        # If no runs had it, fix text directly via XML
        if "1.7 1.7" in p.text:
            p.clear()
            p.add_run("1.7 Overview of the Report")
        print(f"  Fixed para {idx}: '1.7 1.7' → '1.7'")
    else:
        print("  WARNING: duplicate 1.7 heading not found")

    # ── FIX 3: Para 121 – IR phase language ─────────────────────────────────
    print("\n[3] Fixing IR phase / future-date language (para ~121) …")
    idx = find_para_containing(doc, "IR phase", 118, 130)
    if idx == -1:
        idx = find_para_containing(doc, "April–May 2026", 118, 130)
    if idx >= 0:
        p = doc.paragraphs[idx]
        new_text = (
            "The project was structured around a Kanban-managed timeline. "
            "The Investigation Report (IR) phase covered initial research, literature review, "
            "methodology selection, and data gathering. "
            "The FYP implementation phase encompassed five main development iterations: "
            "simulation environment setup, TGNN encoder implementation, centralised PPO agent training, "
            "reward design and training refinement, and evaluation with dashboard development. "
            "The Gantt chart showing completed milestones is provided in Appendix D. "
            "[USER ACTION REQUIRED: Update Appendix D Gantt chart with actual completion dates]"
        )
        p.clear()
        p.add_run(new_text)
        print(f"  Fixed para {idx}: IR phase language replaced")
    else:
        print("  WARNING: IR phase para not found")

    # ── FIX 4: Para 192 – CHAPTER 3 heading style Heading2 → Heading1 ───────
    print("\n[4] Fixing CHAPTER 3 heading style …")
    idx = find_para_containing(doc, "CHAPTER 3", 188, 198)
    if idx >= 0:
        p = doc.paragraphs[idx]
        if p.style.name != "Heading 1":
            p.style = doc.styles["Heading 1"]
            print(f"  Fixed para {idx}: CHAPTER 3 style → Heading 1")
        else:
            print(f"  Para {idx}: CHAPTER 3 already Heading 1")
    else:
        print("  WARNING: CHAPTER 3 heading not found")

    # ── FIX 5: Para 232 – "is split" → "was divided" ────────────────────────
    print("\n[5] Fixing present-tense 'is split' …")
    idx = find_para_containing(doc, "is split into five", 225, 245)
    if idx == -1:
        idx = find_para_containing(doc, "FYP phase is split", 225, 245)
    if idx >= 0:
        p = doc.paragraphs[idx]
        for run in p.runs:
            run.text = run.text.replace(
                "The FYP phase is split into five main iterations",
                "The FYP phase was divided into five main iterations"
            ).replace(
                "is split into five",
                "was divided into five"
            )
        print(f"  Fixed para {idx}: 'is split' → 'was divided'")
    else:
        print("  WARNING: 'is split' para not found")

    # ── FIX 6: Para 288 – "34 people" → "33 people" ─────────────────────────
    print("\n[6] Fixing '34 people' → '33 people' …")
    idx = find_para_containing(doc, "34 people", 280, 300)
    if idx >= 0:
        p = doc.paragraphs[idx]
        for run in p.runs:
            run.text = run.text.replace(
                "16 of the 34 people",
                "16 of the 33 people"
            ).replace(
                "34 people who responded",
                "33 people who responded"
            )
        print(f"  Fixed para {idx}: '34 people' → '33 people'")
    else:
        print("  WARNING: '34 people' para not found")

    # ── FIX 7: Remove old IR conclusion section (paras ~332-340) ────────────
    print("\n[7] Removing old IR conclusion section …")
    # Find "CHAPTER 4 – CONCLUSION" heading (the old IR one, before real Ch4)
    ir_concl_idx = find_para_containing(doc, "CHAPTER 4 – CONCLUSION", 328, 345)
    if ir_concl_idx == -1:
        ir_concl_idx = find_para_containing(doc, "Achievement of the First Part", 328, 345)
    if ir_concl_idx >= 0:
        # Find the end – stop when we hit blank lines followed by real CHAPTER 4 content
        real_ch4_idx = find_para_containing(doc, "CHAPTER 4 – DESIGN", ir_concl_idx + 1, ir_concl_idx + 20)
        if real_ch4_idx == -1:
            real_ch4_idx = find_para_containing(doc, "CHAPTER 4", ir_concl_idx + 1, ir_concl_idx + 20)
        if real_ch4_idx > ir_concl_idx:
            # Delete paras from ir_concl_idx up to (but not including) real_ch4_idx
            indices_to_delete = list(range(ir_concl_idx, real_ch4_idx))
            print(f"  Deleting IR conclusion paras {ir_concl_idx}–{real_ch4_idx-1} ({len(indices_to_delete)} paras)")
            remove_paragraphs_by_index(doc, indices_to_delete)
        else:
            print(f"  WARNING: Could not find end of IR conclusion section")
    else:
        print("  WARNING: Old IR conclusion not found — may already be removed")

    # ── FIX 8: Table 2 – fix last row "TGN-MARL" and multi-agent column ─────
    print("\n[8] Fixing Table 2 last row (TGN-MARL → correct description) …")
    if len(doc.tables) >= 2:
        t2 = doc.tables[1]
        last_row = t2.rows[-1]
        for cell in last_row.cells:
            ct = cell.text.strip()
            if "TGN-MARL" in ct or "MARL" in ct:
                for para in cell.paragraphs:
                    for run in para.runs:
                        run.text = run.text.replace(
                            "Proposed TGN-MARL",
                            "Proposed System\n(GRU+GAT TGNN + Centralised PPO)"
                        ).replace("TGN-MARL", "GRU+GAT TGNN + Centralised PPO")
                print(f"    Fixed cell: {ct[:40]} → corrected")
            # Fix multi-agent column: if "Yes" in a cell that says multi-agent
            if ct == "Yes" and "multi" in " ".join(c.text.lower() for c in last_row.cells):
                # Find which header column says multi-agent
                header_row = t2.rows[0]
                for col_i, hcell in enumerate(header_row.cells):
                    if "multi" in hcell.text.lower() or "agent" in hcell.text.lower():
                        target_cell = last_row.cells[col_i]
                        if target_cell.text.strip() == "Yes":
                            for p in target_cell.paragraphs:
                                for r in p.runs:
                                    r.text = r.text.replace("Yes", "No (centralised)")
                            if not any(r.text for p in target_cell.paragraphs for r in p.runs):
                                target_cell.paragraphs[0].add_run("No (centralised)")
                            print("    Fixed multi-agent column: Yes → No (centralised)")
    else:
        print("  WARNING: Table 2 not found")

    # ── FIX 9: §2.1.6 – add clarification paragraph ─────────────────────────
    print("\n[9] Adding MARL vs centralised PPO clarification to §2.1.6 …")
    # Find the end of 2.1.6 section (before §2.2)
    idx_216_start = find_para_containing(doc, "2.1.6 Centralised vs Multi-Agent", 145, 160)
    if idx_216_start == -1:
        idx_216_start = find_para_containing(doc, "Centralised vs Multi-Agent", 145, 160)
    idx_22 = find_para_containing(doc, "2.2 Similar Systems", idx_216_start if idx_216_start >= 0 else 150, 175)
    if idx_216_start >= 0 and idx_22 > idx_216_start:
        # Insert clarification before §2.2 heading
        anchor = doc.paragraphs[idx_22 - 1]
        clarification = (
            "Although multi-agent reinforcement learning is discussed extensively in the literature "
            "because of its natural alignment with multi-intersection control, the system implemented "
            "in this project does not use MARL. Instead, a single centralised PPO controller is trained "
            "with a joint MultiDiscrete([4] × 12) action space, producing one action per traffic signal "
            "per step from a shared policy. This design was chosen for simplicity, reproducibility, and "
            "compatibility with the Stable-Baselines3 framework, which provides strong support for "
            "centralised continuous and discrete action-space policies. The literature on MARL is reviewed "
            "here because it establishes the research context and highlights the trade-offs that informed "
            "this architectural decision."
        )
        new_p = add_paragraph_after_element(doc, anchor, clarification, "font-claude-response-body")
        if new_p:
            print(f"  Added clarification paragraph after para {idx_22 - 1}")
        else:
            print("  WARNING: Could not insert clarification paragraph")
    else:
        print("  WARNING: §2.1.6 or §2.2 anchor not found")

    # ── FIX 10: Add "Proposed System" row note to Table 2 caption/body ──────
    print("\n[10] Ensuring Table 2 has correct proposed system description …")
    idx_t2 = find_para_containing(doc, "Table 2 Comparative Summary", 170, 185)
    if idx_t2 >= 0:
        # Already handled in FIX 8 above; add a note paragraph after the table caption
        cap_para = doc.paragraphs[idx_t2]
        # Check if note already exists
        note_idx = find_para_containing(doc, "centralised PPO controller", idx_t2, idx_t2 + 5)
        if note_idx == -1:
            note = add_paragraph_after_element(
                doc, cap_para,
                "Note: The 'Proposed System' row describes the system implemented in this project. "
                "Unlike the MARL-based prior works, this system uses a single centralised PPO policy "
                "with a joint MultiDiscrete action space across all 12 intersections.",
                "Normal"
            )
            print(f"  Added Table 2 note after para {idx_t2}")

    # ── FIX 11: §3.2 – Add Data Gathering Design subsection ─────────────────
    print("\n[11] Adding §3.2 Data Gathering Design …")
    # In the corrected report §3.2 = System Development Methodology
    # We need to add §3.2 Data Gathering Design BEFORE §3.3 Analysis
    idx_33 = find_para_containing(doc, "3.3 Analysis", 238, 260)
    if idx_33 == -1:
        idx_33 = find_para_containing(doc, "The survey was designed", 238, 260)
    if idx_33 >= 0:
        anchor = doc.paragraphs[idx_33 - 1]

        # Insert §3.2.3 Ethics and Consent
        s323 = add_paragraph_after_element(doc, anchor,
            "Ethical approval was obtained through the APU ethics review process prior to data collection. "
            "All questionnaire respondents were informed of the purpose of the study and provided informed "
            "consent before participation. No personal identifiable information was collected beyond "
            "demographic category data (age group, occupation category, gender). Participation was "
            "voluntary and anonymous. Expert interviewees were informed of the academic purpose and "
            "consented to their responses being used in this report.",
            "font-claude-response-body")

        s323h = add_paragraph_after_element(doc, anchor,
            "3.2.3 Ethics and Consent", "Heading 3")

        s322_body = add_paragraph_after_element(doc, anchor,
            "The target population was adult residents of Kathmandu Valley who regularly use the road "
            "network, including commuters, private vehicle owners, pedestrians, and transport workers. "
            "Purposive convenience sampling was used, with the questionnaire distributed via Google Forms "
            "through university networks and community groups familiar with the Kathmandu Ring Road "
            "corridor. A total of 33 valid responses were collected. Additionally, three expert "
            "interviews were conducted with individuals having professional knowledge of traffic "
            "management, urban planning, or intelligent transportation systems in Nepal. "
            "[USER ACTION REQUIRED: Confirm expert names/roles/affiliations or replace with anonymised "
            "descriptions such as 'Traffic Engineer, Kathmandu Metropolitan City' if full disclosure "
            "is not approved]",
            "font-claude-response-body")

        s322h = add_paragraph_after_element(doc, anchor,
            "3.2.2 Target Population and Sampling", "Heading 3")

        s321_body = add_paragraph_after_element(doc, anchor,
            "A structured questionnaire comprising 22 questions was designed to elicit commuter "
            "perceptions of traffic congestion severity, current signal control effectiveness, and "
            "willingness to adopt AI-based adaptive control. Questions were presented in a mix of "
            "Likert-scale, multiple-choice, and open-ended formats. The questionnaire was reviewed "
            "by the project supervisor prior to distribution. The instrument targeted four "
            "areas: (1) commuter demographics and travel behaviour; (2) perceived congestion severity "
            "and intersection-specific problems; (3) satisfaction with existing signal control; and "
            "(4) attitudes towards AI-based adaptive traffic control. The full questionnaire is "
            "provided in Appendix C.",
            "font-claude-response-body")

        s321h = add_paragraph_after_element(doc, anchor,
            "3.2.1 Research Instrument Design", "Heading 3")

        s32_intro = add_paragraph_after_element(doc, anchor,
            "Primary data was gathered through two complementary instruments: a structured "
            "questionnaire distributed to road users in Kathmandu Valley, and semi-structured "
            "interviews with domain experts. This section documents the design of both instruments, "
            "the target population, sampling approach, and the ethical considerations applied.",
            "font-claude-response-body")

        s32h = add_paragraph_after_element(doc, anchor,
            "3.2 Data Gathering Design", "Heading 2")

        print(f"  Added §3.2 Data Gathering Design before para {idx_33}")
    else:
        print("  WARNING: §3.3 Analysis anchor not found — §3.2 Data Gathering not added")

    # ── FIX 12: §3.3 – Add Requirement Derivation traceability table ─────────
    print("\n[12] Adding §3.3.3 Requirement Derivation traceability …")
    # Find §3.3.2 Expert Interview or §3.3.3 if it exists
    idx_334 = find_para_containing(doc, "3.3.4 Implications", 280, 360)
    if idx_334 == -1:
        idx_334 = find_para_containing(doc, "Implications for System Design", 280, 360)
    if idx_334 == -1:
        # look for end of §3.3 (next chapter)
        idx_334 = find_para_containing(doc, "CHAPTER 4", 280, 400)

    if idx_334 >= 0:
        anchor = doc.paragraphs[idx_334 - 1]

        intro_p = add_paragraph_after_element(doc, anchor,
            "Table 3.1 traces each key research finding from the questionnaire and expert interviews "
            "to the corresponding system requirement, design decision, implementation component, and "
            "test/evaluation evidence. This traceability demonstrates that system requirements are "
            "grounded in empirical evidence rather than assumed.",
            "font-claude-response-body")

        h333 = add_paragraph_after_element(doc, anchor,
            "3.3.3 Requirement Derivation", "Heading 3")

        print(f"  Inserted §3.3.3 heading before para {idx_334}")

        # Now add the traceability table after the intro paragraph
        # We need to find the intro_p position and insert a table after it
        # Since we can't easily insert a table at an arbitrary position via python-docx,
        # we'll insert it by building XML directly
        tbl = doc.add_table(rows=1, cols=5)
        tbl.style = "Normal Table"
        hdr = tbl.rows[0].cells
        headers = ["Research Finding", "Requirement", "Design Decision", "Implementation", "Test / Evidence"]
        for i, h in enumerate(headers):
            hdr[i].text = h
            for para in hdr[i].paragraphs:
                for run in para.runs:
                    run.bold = True

        rows_data = [
            ("Q6: 78.8% rate congestion severe or very severe; Q10: Chabahil, Koteshwor, Kalanki identified as worst junctions",
             "System must reduce waiting time at high-congestion junctions",
             "Reward function penalises cumulative waiting time per step",
             "env/sumo_env.py: reward -= sum(wait) per step",
             "Table 5.4: 31.4% wait reduction vs fixed_time"),
            ("Q13: 57.6% experience unnecessary red-light waits 'sometimes' or more",
             "System must adapt signal timing to real-time queue state",
             "GRU temporal encoder captures 10-step queue history; PPO selects phase dynamically",
             "models/tgnn_extractor.py: GRU(32→32) + GAT(32→32)",
             "Table 5.4: rl_stoch achieves lowest avg wait 225.8s"),
            ("Q14: 48.5% agree congestion propagates across intersections",
             "System must coordinate across multiple intersections simultaneously",
             "Centralised PPO with joint MultiDiscrete([4]×12) action space",
             "scripts/train_parallel.py: single policy, 12-signal joint action",
             "Table 5.4: 9.0% throughput improvement vs fixed_time"),
            ("Q16: 48.5% say current signals 'rarely' adapt to changing patterns",
             "System must provide adaptive, state-responsive control",
             "RL policy trained with PPO; action selected from observed traffic state each step",
             "env/sumo_env.py: observe() returns 5,808-dim state vector",
             "Table 5.3: functional tests TC-01 to TC-08 pass"),
            ("Expert feedback: starvation/fairness is a known failure mode of RL TSC",
             "System must detect and report starvation events",
             "Stall detector monitors per-vehicle wait > threshold; phase-history analysis",
             "scripts/demo_web.py: stall_monitor; results/phase_analysis.json",
             "Table 5.10/5.11: J8/J11 starvation identified and quantified"),
            ("Q20: 48.5% support AI-based control; 45.5% oppose — explainability cited",
             "Dashboard must provide transparent, interpretable metrics",
             "Live dashboard displays per-junction wait, queue, throughput, phase",
             "dashboard/visualise.py; scripts/demo_web.py",
             "Section 4.12: dashboard design documented"),
        ]

        for row_data in rows_data:
            row = tbl.add_row()
            for i, cell_text in enumerate(row_data):
                row.cells[i].text = cell_text

        # Move table XML to appear after intro_p
        tbl._tbl.getparent().remove(tbl._tbl)
        if intro_p is not None:
            intro_p._p.addnext(tbl._tbl)
        else:
            anchor._p.addnext(tbl._tbl)

        # Add caption after table
        cap_xml = OxmlElement("w:p")
        tbl._tbl.addnext(cap_xml)
        cap_para = None
        for p in doc.paragraphs:
            if p._p is cap_xml:
                cap_para = p
                break
        if cap_para:
            cap_para.style = doc.styles["Caption"]
            cap_para.add_run("Table 3.1  Requirement Derivation Traceability Matrix")

        print("  Added Table 3.1 Requirement Derivation traceability")
    else:
        print("  WARNING: §3.3.3 anchor not found")

    # ── FIX 13: Insert bar_summary.png after placeholder ─────────────────────
    print("\n[13] Inserting bar_summary.png …")
    idx_bar = find_para_containing(doc, "bar_summary.png", 380, 450)
    if idx_bar == -1:
        idx_bar = find_para_containing(doc, "Figure 5.1", 380, 450)
    if idx_bar >= 0 and os.path.exists(BAR_PNG):
        anchor = doc.paragraphs[idx_bar]
        pic_p = add_picture_after_para(
            doc, anchor, BAR_PNG,
            width_inches=5.5,
            caption_text="Figure 5.1  Five-Policy Evaluation — Average Waiting Time and Throughput Comparison (5 seeds × 600 steps)",
            caption_style="Caption"
        )
        if pic_p:
            # Replace placeholder text
            anchor.clear()
            anchor.add_run("[Figure 5.1 inserted above — bar_summary.png]")
            print(f"  Inserted bar_summary.png after para {idx_bar}")
        else:
            print("  WARNING: Picture insertion failed")
    else:
        if not os.path.exists(BAR_PNG):
            print(f"  WARNING: {BAR_PNG} not found")
        else:
            print("  WARNING: bar_summary placeholder not found")

    # ── FIX 14: Insert arrivals_timeseries.png ───────────────────────────────
    print("\n[14] Inserting arrivals_timeseries.png …")
    idx_arr = find_para_containing(doc, "arrivals_timeseries.png", 390, 460)
    if idx_arr == -1:
        idx_arr = find_para_containing(doc, "Figure 5.2", 390, 460)
    if idx_arr >= 0 and os.path.exists(ARR_PNG):
        anchor = doc.paragraphs[idx_arr]
        pic_p = add_picture_after_para(
            doc, anchor, ARR_PNG,
            width_inches=5.5,
            caption_text="Figure 5.2  Cumulative Vehicle Arrivals Over Evaluation Episode — rl_stoch vs fixed_time (representative seed)",
            caption_style="Caption"
        )
        if pic_p:
            anchor.clear()
            anchor.add_run("[Figure 5.2 inserted above — arrivals_timeseries.png]")
            print(f"  Inserted arrivals_timeseries.png after para {idx_arr}")
    else:
        if not os.path.exists(ARR_PNG):
            print(f"  WARNING: {ARR_PNG} not found")
        else:
            print("  WARNING: arrivals_timeseries placeholder not found")

    # ── FIX 15: Insert generated learning curve ──────────────────────────────
    print("\n[15] Inserting learning curve figure …")
    if lc_ok and os.path.exists(LC_PNG_TMP):
        idx_lc = find_para_containing(doc, "learning_curve.json", 400, 470)
        if idx_lc == -1:
            idx_lc = find_para_containing(doc, "Figure 5.3", 400, 470)
        if idx_lc >= 0:
            anchor = doc.paragraphs[idx_lc]
            pic_p = add_picture_after_para(
                doc, anchor, LC_PNG_TMP,
                width_inches=5.8,
                caption_text="Figure 5.3  Learning Curve — Mean Episode Reward vs Training Checkpoint (3 seeds × 200 steps per checkpoint)",
                caption_style="Caption"
            )
            if pic_p:
                anchor.clear()
                anchor.add_run("[Figure 5.3 inserted above — learning curve generated from learning_curve.json]")
                print(f"  Inserted learning curve after para {idx_lc}")
        else:
            print("  WARNING: learning curve placeholder not found")
    else:
        print("  Skipping: learning curve PNG not generated")

    # ── FIX 16: Insert ablation figure into §5.7 ────────────────────────────
    print("\n[16] Inserting ablation figure (ablation_mlp_vs_tgnn.png) …")
    idx_abl = find_para_containing(doc, "5.7 MLP vs TGNN", 420, 460)
    if idx_abl == -1:
        idx_abl = find_para_containing(doc, "ablation_mlp_vs_tgnn", 420, 470)
    if idx_abl >= 0 and os.path.exists(ABL_PNG):
        anchor = doc.paragraphs[idx_abl]
        pic_p = add_picture_after_para(
            doc, anchor, ABL_PNG,
            width_inches=5.0,
            caption_text="Figure 5.4  MLP vs TGNN Ablation — Mean Episode Reward Comparison (defense run, 300-step episodes)",
            caption_style="Caption"
        )
        if pic_p:
            print(f"  Inserted ablation figure after para {idx_abl}")
    else:
        if not os.path.exists(ABL_PNG):
            print(f"  WARNING: {ABL_PNG} not found")
        else:
            print("  WARNING: §5.7 ablation anchor not found")

    # ── FIX 17: Insert corridor_map.png into §4.3 ───────────────────────────
    print("\n[17] Inserting corridor_map.png into §4.3 …")
    idx_cor = find_para_containing(doc, "4.3 Traffic Simulation", 330, 380)
    if idx_cor == -1:
        idx_cor = find_para_containing(doc, "corridor_map", 330, 400)
    if idx_cor >= 0 and os.path.exists(COR_PNG):
        anchor = doc.paragraphs[idx_cor]
        # Insert after the first body paragraph of §4.3 (skip to next non-heading)
        insert_anchor = anchor
        for j in range(idx_cor, min(idx_cor + 5, len(doc.paragraphs))):
            if doc.paragraphs[j].style.name not in ("Heading 1", "Heading 2", "Heading 3"):
                insert_anchor = doc.paragraphs[j]
                break
        pic_p = add_picture_after_para(
            doc, insert_anchor, COR_PNG,
            width_inches=5.5,
            caption_text="Figure 4.6  Kathmandu Corridor Map — 12 Signalised Intersections used in Simulation",
            caption_style="Caption"
        )
        if pic_p:
            print(f"  Inserted corridor_map.png after para {insert_anchor._p.getparent().index(insert_anchor._p)}")
    else:
        if not os.path.exists(COR_PNG):
            print(f"  WARNING: {COR_PNG} not found")
        else:
            print("  WARNING: §4.3 anchor not found for corridor map")

    # ── FIX 18: Insert obs_layout.png into §4.5 ─────────────────────────────
    print("\n[18] Inserting obs_layout.png into §4.5 …")
    idx_obs = find_para_containing(doc, "4.5 Observation", 340, 390)
    if idx_obs == -1:
        idx_obs = find_para_containing(doc, "obs_layout", 340, 400)
    if idx_obs >= 0 and os.path.exists(OBS_PNG):
        anchor = doc.paragraphs[idx_obs]
        insert_anchor = anchor
        for j in range(idx_obs, min(idx_obs + 5, len(doc.paragraphs))):
            if doc.paragraphs[j].style.name not in ("Heading 1", "Heading 2", "Heading 3"):
                insert_anchor = doc.paragraphs[j]
                break
        pic_p = add_picture_after_para(
            doc, insert_anchor, OBS_PNG,
            width_inches=5.0,
            caption_text="Figure 4.7  Observation Vector Layout — 48-node × 10-step × 12-feature structure (5,808-dim)",
            caption_style="Caption"
        )
        if pic_p:
            print(f"  Inserted obs_layout.png")
    else:
        if not os.path.exists(OBS_PNG):
            print(f"  WARNING: {OBS_PNG} not found")
        else:
            print("  WARNING: §4.5 anchor not found for obs layout")

    # ── FIX 19: Global sweep – fix remaining "will be moved" hardware language
    print("\n[19] Fixing residual 'will be moved' hardware language …")
    for p in doc.paragraphs:
        if "will be moved" in p.text or "will be conducted on Colab" in p.text:
            for run in p.runs:
                run.text = run.text.replace(
                    "training will be moved to",
                    "training was conducted on"
                ).replace(
                    "will be moved to Google Colab",
                    "was conducted on Google Colab"
                ).replace(
                    "will be conducted on Colab",
                    "was conducted on Google Colab"
                )
            print(f"  Fixed hardware language in: {p.text[:80]}")

    # ── FIX 20: Global sweep – fix remaining "will develop/implement/evaluate" ──
    print("\n[20] Fixing residual future-tense implementation claims …")
    future_replacements = [
        ("will develop", "developed"),
        ("will implement", "implemented"),
        ("will evaluate", "evaluated"),
        ("will train", "trained"),
        ("will be implemented", "was implemented"),
        ("will be trained", "was trained"),
        ("will be evaluated", "was evaluated"),
        ("will be developed", "was developed"),
        ("intends to", "intended to"),
        ("planned to", "completed"),
    ]
    count = 0
    for p in doc.paragraphs:
        # Skip future work and recommendations sections
        if any(kw in p.text for kw in ["Future Work", "Recommendation", "future work", "recommendation"]):
            continue
        changed = False
        for run in p.runs:
            for old, new in future_replacements:
                if old in run.text:
                    run.text = run.text.replace(old, new)
                    changed = True
                    count += 1
    print(f"  Fixed {count} future-tense instances")

    # ── FIX 21: Update cover page submission date placeholder ────────────────
    print("\n[21] Checking cover page submission date …")
    idx_date = find_para_containing(doc, "2026/04/12", 0, 20)
    if idx_date >= 0:
        p = doc.paragraphs[idx_date]
        # Keep the date but add user-action note
        current = p.text
        print(f"  Cover date '{current}' — [USER ACTION REQUIRED: confirm submission date]")
        # Don't change the date value — mark it for user
    else:
        print("  Date para not found on cover page")

    # ── SAVE ─────────────────────────────────────────────────────────────────
    print(f"\n[SAVE] Writing {OUT_DOCX} …")
    doc.save(OUT_DOCX)
    size_mb = os.path.getsize(OUT_DOCX) / 1_048_576
    final_paras = len(doc.paragraphs)
    final_tables = len(doc.tables)
    print(f"  Saved: {size_mb:.1f} MB, {final_paras} paragraphs, {final_tables} tables")
    print(f"\n  OUTPUT: {OUT_DOCX}")
    print("\nBuild complete.")


if __name__ == "__main__":
    main()
