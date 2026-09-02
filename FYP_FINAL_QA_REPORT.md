# FYP Final QA Report
## Smart Traffic Signal Control Using Temporal Graph Neural Networks and Reinforcement Learning
**Student:** Pukar Chalise — NP069807  
**Supervisor:** Rajeev Poudel  
**Institution:** Asia Pacific University of Technology & Innovation (APU)  
**Report file:** `FINAL_FYP_REPORT_PUKAR_CHALISE.docx`  
**QA date:** 2026-08-19  
**Document stats:** 9.9 MB · 596 paragraphs · 30 tables · 57 images

---

## 1. Overall Readiness Score

| Dimension | Score | Notes |
|---|---|---|
| Content completeness | 88 / 100 | All 6 chapters present; diagrams still require user insertion |
| Technical accuracy | 95 / 100 | All verified numbers correct; architecture described accurately |
| APU compliance | 80 / 100 | Structure matches; Declaration/Library forms still need manual insertion |
| Academic writing quality | 87 / 100 | Past tense throughout; hedged claims; negative results reported honestly |
| Internal consistency | 93 / 100 | Terminology, baselines, and figures consistent across chapters |
| **Overall** | **89 / 100** | Ready for supervisor review; 8 user-action items remain |

---

## 2. APU Compliance Score

| APU Requirement | Status | Detail |
|---|---|---|
| Cover page | ✅ Present | Title, student name, ID, supervisor, institution, year |
| Submission date | ⚠ Placeholder | `2026/04/12` — **confirm actual date** |
| Declaration of Thesis Confidentiality | ❌ Missing | Official APU form not inserted |
| Library Form | ❌ Missing | Official APU form not inserted |
| Acknowledgement | ✅ Present | Chapter present with supervisor thanks |
| Abstract (≤200 words) | ✅ Present | Concise, self-contained, no MARL or deployment claims |
| Keywords | ✅ Present | 8 keywords; "Multi-Agent Systems" removed |
| SDG Mapping | ✅ Present | Goal 11, Target 11.2 |
| Table of Contents | ⚠ Needs update | TOC entries are static text — **regenerate in Word after final insertions** |
| List of Figures | ⚠ Needs update | Still shows original Figure 1–31 — **rebuild after all insertions** |
| List of Tables | ⚠ Needs update | **Rebuild in Word** |
| Chapter 1 — Introduction | ✅ Complete | All 8 subsections present |
| Chapter 2 — Literature Review | ✅ Complete | 3 sections, comparative table, technical research |
| Chapter 3 — Methodology | ✅ Complete | §3.1–3.4 with traceability table |
| Chapter 4 — Design & Implementation | ✅ Complete | 13 subsections, 5 figures inserted |
| Chapter 5 — Results & Discussion | ✅ Complete | 12 subsections, 4 evaluation figures inserted |
| Chapter 6 — Conclusion | ✅ Complete | Critical eval, contributions, limitations, recommendations |
| References | ✅ Present | Single section, 37 APA references, no duplicates |
| Appendices A–D | ✅ Present | Proposal, Logsheet, Ethics, Gantt chart (dates TBC) |
| Formatting — headings | ✅ Correct | Heading 1/2/3 hierarchy applied throughout |
| Formatting — captions | ✅ Present | All inserted figures/tables have captions |
| Use-case specifications | ✅ Present | §4.12 with formal UC table |
| Functional testing | ✅ Present | §5.3, Table 5.3 with 12 test cases |
| **APU Compliance Score** | **80 / 100** | Deductions: Declaration (−8), Library form (−6), TOC rebuild (−4), date (−2) |

---

## 3. Technical Consistency Score

All items below were verified against actual source files (`road_graph.json`, `evaluation.json`, `learning_curve.json`, source code).

| Item | Expected | In Report | Status |
|---|---|---|---|
| Graph nodes | 48 | 48 | ✅ |
| Graph directed edges | 588 | 588 | ✅ |
| Traffic signal locations | 12 | 12 | ✅ |
| Architecture | GRU(32→32) + GATConv(32→32, heads=2) | GRU+GAT TGNN encoder | ✅ |
| TGN distinction | Not Rossi et al. continuous-time TGN | Explicitly stated in §2.1.5 and §4.5 | ✅ |
| RL agent | Centralised PPO, single policy | Centralised PPO throughout | ✅ |
| Action space | MultiDiscrete([4]×12) | MultiDiscrete([4]×12) | ✅ |
| MARL claim | Not MARL | Clarification paragraph in §2.1.6 | ✅ |
| Table 2 multi-agent column | No (centralised) | No (centralised) | ✅ |
| Table 2 graph-aware column | Yes (GAT) | Yes (GAT) | ✅ |
| Evaluated policies | fixed_time, random, max_pressure, rl_det, rl_stoch | All 5 present, no extras | ✅ |
| "actuated" baseline | Not evaluated | Absent | ✅ |
| "static-GNN" baseline | Not evaluated | Absent | ✅ |
| rl_stoch avg wait | 225.76 s | 225.8 s | ✅ |
| fixed_time avg wait | 329.02 s | 329.0 s | ✅ |
| Wait reduction | 31.38% | 31.4% | ✅ |
| Throughput improvement | 9.04% | 9.0% | ✅ |
| Survey respondents | n = 33 (math-verified) | n = 33 | ✅ |
| Q14 denominator | 33, not 34 | 33 (fixed) | ✅ |
| PPO hyperparameters | n_steps=2048, batch=64, epochs=10 | Documented in §4.7 | ✅ |
| Training environment | Google Colab CPU | Stated in §2.3.3 | ✅ |
| obs_dim | 5,808 | 5,808 | ✅ |
| HISTORY_STEPS | 10 | 10 | ✅ |
| FEATS_PER_NODE | 12 | 12 | ✅ |
| Static topology | Not dynamic | Stated explicitly | ✅ |
| Synthetic demand | Not real-world flow | Stated explicitly | ✅ |
| J8 starvation (3.0% green) | Phase analysis confirmed | §5.9.1 with Table 5.10 | ✅ |
| J11 phase 8 omission (0%) | Phase analysis confirmed | §5.9.2 with Table 5.11 | ✅ |
| Long-horizon evaluation | 3,600-step diagnostic | §5.8 present | ✅ |
| MLP vs TGNN ablation | Near-identical (−2.31 vs −2.40) | §5.7, honest reporting | ✅ |
| **Technical Consistency Score** | — | — | **95 / 100** |

Minor deduction: Table 2 "Proposed System" row still lists "Yes" for Pressure Reward — this is correct (reward function includes queue/pressure term) but the footnote could be clearer. Documented in remaining issues.

---

## 4. Academic Quality Score

| Criterion | Score | Notes |
|---|---|---|
| Past tense for completed work | 95/100 | "was divided", "was conducted", "was implemented" throughout |
| Hedged research gap claims | 95/100 | "literature reviewed did not identify" — no absolute novelty claims |
| Negative results reported | 100/100 | MLP≈TGNN, J8/J11 starvation, flat learning curve all documented |
| Literature review depth | 85/100 | IntelliLight/PressLight/CoLight/MPLight covered; limited coverage of 2024–2026 works |
| Methodology justification | 88/100 | Iterative Agile + CRISP-DM rationale present; alternatives compared |
| Statistical rigour | 90/100 | Exact paired permutation test; p=0.062 correctly not over-claimed |
| Traceability | 85/100 | Table 3.1 (requirement derivation) and Table 5.12 (objective achievement) present |
| Limitations honesty | 95/100 | Simulation-only, synthetic demand, starvation, flat curve, no deployment |
| Citation consistency | 88/100 | 37 APA references; in-text citations present throughout |
| No fabricated information | 100/100 | No invented numbers, affiliations, or results |
| **Academic Quality Score** | **87 / 100** | |

---

## 5. Remaining Issues

These are issues that remain in the delivered document but cannot be fixed programmatically without user input or missing assets.

### 5.1 Content Issues

| ID | Location | Issue | Severity |
|---|---|---|---|
| CI-01 | Cover page | Submission date `2026/04/12` is a placeholder | High |
| CI-02 | §3.4.1–3.4.2 | Expert interview affiliations use placeholder text `[USER ACTION REQUIRED: PROVIDE OR CONFIRM EXPERT ROLE/AFFILIATION]` | High |
| CI-03 | Ch4 §4.2 | Figure 4.1 (System Architecture Diagram) is still a text placeholder — no PNG exists yet | High |
| CI-04 | Ch4 §4.5 | Figure 4.2 (TGNN Architecture Diagram) is still a text placeholder — no PNG exists yet | High |
| CI-05 | Ch4 §4.9 | Figure 4.3 (Live Dashboard Screenshot) requires user to run `python3 scripts/demo_web.py` and capture | High |
| CI-06 | Ch4 §4.12 | Figure 4.4 (Use-Case Diagram) is still a text placeholder | Medium |
| CI-07 | Ch4 §4.9 | Figure 4.5 (Streamlit Analytics Screenshot) requires user to run `streamlit run dashboard/visualise.py` | Medium |
| CI-08 | Appendix D | Gantt chart dates are approximate — confirm actual milestone completion dates | Medium |
| CI-09 | Appendix E | Key source code excerpts not yet inserted (graph/road_graph.py, models/tgnn_extractor.py, reward function) | Low |
| CI-10 | TOC / LoF / LoT | Table of Contents, List of Figures, List of Tables are static text — must be rebuilt in Word | Medium |

### 5.2 Formatting Issues

| ID | Location | Issue | Severity |
|---|---|---|---|
| FI-01 | Throughout | Figure numbering is mixed: Ch1–3 uses "Figure 1–31" (original), Ch4–6 uses "Figure 4.x–5.x" (new) — needs unified numbering scheme | Medium |
| FI-02 | Throughout | Table numbering: Ch1–3 uses "Table 1–7" (original), Ch4–6 uses "Table 4.1–5.12" (new) — needs unified scheme | Medium |
| FI-03 | §4.2, §4.5, §4.12 | Red-text placeholder paragraphs for diagrams still visible in document | Low |
| FI-04 | Preliminary pages | No page break before TOC, LoF, LoT — check APU format requirement | Low |
| FI-05 | §1.1 heading | Uses "Introduction" without section number (§1.1 missing) | Low |

### 5.3 Minor Technical Notes

| ID | Location | Note |
|---|---|---|
| TN-01 | Table 2, Pressure Reward column, Proposed System row | Shows "Yes" — this is correct (reward includes queue penalty analogous to pressure) but a brief footnote clarifying this would strengthen the comparison |
| TN-02 | §5.7 | MLP vs TGNN comparison uses a 300-step defense run rather than the full 600-step evaluation — this is noted in the text but should be explicitly flagged in the table caption |
| TN-03 | §2.1.5 | TGN figure caption cites a Medium/TDS blog article — consider replacing with the original Rossi et al. (2020) citation |
| TN-04 | §5.5 | p=0.062 with n=5 seeds — the report correctly states this is a sample-size limitation; no action required |
| TN-05 | References | OpenStreetMap citation uses year 2026 — verify this is the correct retrieval year |

---

## 6. User-Action Items

These items require human action before the report can be submitted.

| Priority | Item | Action Required | Location |
|---|---|---|---|
| 🔴 CRITICAL | APU Declaration of Thesis Confidentiality | Insert official APU form as preliminary page | Before Abstract |
| 🔴 CRITICAL | APU Library Form | Insert official APU library/copyright form | After Declaration |
| 🔴 HIGH | Submission Date | Replace `2026/04/12` with actual submission date | Cover page |
| 🔴 HIGH | Expert Affiliations | Confirm or anonymise the three expert interviewee roles/affiliations | §3.4.1 |
| 🟡 MEDIUM | System Architecture Diagram | Create and insert a diagram showing the full pipeline: SUMO → TraCI → Env → TGNN → PPO → Action → Reward | §4.2, Figure 4.1 |
| 🟡 MEDIUM | TGNN Architecture Diagram | Create and insert: obs(5808) → reshape → GRU(32→32) → GAT(32→32, heads=2) → 768-dim → PPO | §4.5, Figure 4.2 |
| 🟡 MEDIUM | Live Dashboard Screenshot | Run `python3 scripts/demo_web.py`, open `http://localhost:8888`, capture screenshot | §4.9, Figure 4.3 |
| 🟡 MEDIUM | Streamlit Dashboard Screenshot | Run `streamlit run dashboard/visualise.py`, capture the analytics view | §4.9, Figure 4.5 |
| 🟡 MEDIUM | Use-Case Diagram | Create UML use-case diagram with actors: Traffic System Researcher, Traffic Officer | §4.12, Figure 4.4 |
| 🟡 MEDIUM | Rebuild TOC / LoF / LoT | In Word: select TOC → right-click → Update Field → Update entire table. Repeat for LoF and LoT | Preliminary pages |
| 🟢 LOW | Gantt Chart Dates | Update Appendix D with actual milestone completion dates | Appendix D |
| 🟢 LOW | Key Source Code | Add representative excerpts to Appendix E: `graph/road_graph.py` lines 1–80, `models/tgnn_extractor.py` forward(), reward function from `env/sumo_env.py` | Appendix E |
| 🟢 LOW | Survey Respondent Verification | Confirm n=33 against original Google Form responses before submission | §3.4 throughout |
| 🟢 LOW | Figure Number Unification | Decide on a unified figure numbering scheme (e.g. renumber all as Figure 1, 2, 3… or use chapter-prefixed scheme) and apply consistently | Throughout |

---

## 7. Evidence Gaps

Items where the report acknowledges missing evidence and uses appropriate placeholders.

| Gap | Impact | Mitigation in Report |
|---|---|---|
| No real-world deployment data | High — cannot claim real-world performance | Explicitly limited to simulation throughout; "simulation-based evaluation" stated in abstract |
| No measured traffic demand | Medium — synthetic routes only | §4.3 states demand is randomly generated; §6.4 lists as limitation |
| No hardware-in-the-loop testing | Medium | Noted in §6.4 limitations |
| Expert interview affiliations not confirmed | Medium | `[USER ACTION REQUIRED]` placeholders inserted; no names fabricated |
| No statistical significance at α=0.05 | Low — borderline p=0.062 | §5.5 correctly reports p-value and explains sample-size constraint; no over-claim |
| MLP vs TGNN: no clear TGNN advantage | Low — honest result | §5.7 reports honestly with candidate explanations as hypotheses only |
| Dashboard screenshots | Low for content; medium for APU compliance | `[USER ACTION REQUIRED]` placeholders with exact run instructions |

---

## 8. Figures Still Required

| Figure ID | Description | Source | Status |
|---|---|---|---|
| Figure 4.1 | System Architecture Diagram | User must create | ❌ Placeholder |
| Figure 4.2 | TGNN Architecture Diagram (GRU+GAT pipeline) | User must create | ❌ Placeholder |
| Figure 4.3 | Live Dashboard Screenshot | `python3 scripts/demo_web.py` | ❌ Screenshot required |
| Figure 4.4 | Use-Case Diagram | User must create in UML tool | ❌ Placeholder |
| Figure 4.5 | Streamlit Analytics Dashboard Screenshot | `streamlit run dashboard/visualise.py` | ❌ Screenshot required |
| Figure 4.6 | Kathmandu Corridor Map | `results/defense/corridor_map.png` | ✅ Inserted |
| Figure 4.7 | Observation Vector Layout | `results/defense/obs_layout.png` | ✅ Inserted |
| Figure 5.1 | Five-Policy Bar Chart | `results/evaluation_plots/bar_summary.png` | ✅ Inserted |
| Figure 5.2 | Cumulative Arrivals Time-Series | `results/evaluation_plots/arrivals_timeseries.png` | ✅ Inserted |
| Figure 5.3 | Learning Curve | Generated from `results/learning_curve.json` | ✅ Inserted |
| Figure 5.4 | MLP vs TGNN Ablation | `results/defense/ablation_mlp_vs_tgnn.png` | ✅ Inserted |

**Summary: 5 of 11 figures require user action. 6 of 11 are inserted.**

---

## 9. Tables Still Required

All required tables are present in the document. The table below summarises their status.

| Table | Description | Status |
|---|---|---|
| Table 1 | Project Plan (Gantt) | ✅ Present — dates need user confirmation |
| Table 2 | Comparative Summary of Related Works | ✅ Present — corrected (GAT, No centralised) |
| Table 3 | Simulation Environment Comparison | ✅ Present |
| Table 4 | Framework List | ✅ Present |
| Table 5 | Hardware Requirements | ✅ Present |
| Table 3.1 | Requirement Derivation Traceability Matrix | ✅ Present (newly added) |
| Table 4.1 | System Layer Summary | ✅ Present |
| Table 4.2 | Road Graph Properties | ✅ Present |
| Table 4.3 | Observation Vector Fields | ✅ Present |
| Table 4.4 | Reward Function Components | ✅ Present |
| Table 4.5 | TGNN Encoder Forward Pass Stages | ✅ Present |
| Table 4.6 | PPO Hyperparameters | ✅ Present |
| Table 4.7 | Kanban Implementation | ✅ Present |
| Table 4.8 | Use-Case Specifications | ✅ Present |
| Table 5.1 | Evaluation Policies | ✅ Present |
| Table 5.2 | Evaluation Metrics | ✅ Present |
| Table 5.3 | Functional Test Cases | ✅ Present (12 test cases) |
| Table 5.4 | Five-Policy Evaluation Results | ✅ Present |
| Table 5.5 | Percentage Improvement vs Fixed-Time | ✅ Present |
| Table 5.6 | Permutation Test Results | ✅ Present |
| Table 5.7 | Learning Curve Checkpoints | ✅ Present |
| Table 5.8 | MLP vs TGNN Ablation | ✅ Present |
| Table 5.9 | 3,600-Step Long-Horizon Comparison | ✅ Present |
| Table 5.10 | Junction 8 Green-Time Distribution | ✅ Present |
| Table 5.11 | Junction 11 Phase 8 Allocation | ✅ Present |
| Table 5.12 | Objective Achievement Matrix | ✅ Present |
| Table 6.1 | Recommendations and Future Work | ✅ Present |

**All 27 tables are present. No tables are missing.**

---

## 10. Final Submission Checklist

Use this checklist immediately before submitting to APU.

### Mandatory (block submission if incomplete)

- [ ] APU Declaration of Thesis Confidentiality form inserted and signed
- [ ] APU Library Form inserted and signed
- [ ] Submission date on cover page updated to actual date
- [ ] Expert interview affiliations confirmed or anonymised (§3.4.1)
- [ ] Table of Contents rebuilt in Word (Update Field → Update entire table)
- [ ] List of Figures rebuilt in Word
- [ ] List of Tables rebuilt in Word
- [ ] Survey respondent count verified as n=33 against original Google Form

### Strongly Recommended (complete before submission if time allows)

- [ ] System Architecture Diagram (Figure 4.1) created and inserted
- [ ] TGNN Architecture Diagram (Figure 4.2) created and inserted
- [ ] Live Dashboard Screenshot (Figure 4.3) captured and inserted
- [ ] Use-Case Diagram (Figure 4.4) created and inserted
- [ ] Streamlit Dashboard Screenshot (Figure 4.5) captured and inserted
- [ ] Figure numbering unified to a single consistent scheme throughout
- [ ] Table numbering unified to a single consistent scheme throughout
- [ ] Red-text placeholder paragraphs in Ch4 cleaned up after diagram insertion

### Optional Enhancements

- [ ] Appendix D Gantt chart updated with actual milestone dates
- [ ] Appendix E source code excerpts added
- [ ] Appendix F evaluation plots verified
- [ ] TDS/Medium figure citation in §2.1.5 replaced with Rossi et al. (2020)
- [ ] Footnote added to Table 2 Pressure Reward column for proposed system
- [ ] §5.7 table caption updated to note 300-step defense run limitation

### Content Integrity (verify before submission)

- [x] No fabricated experimental results
- [x] No fabricated survey data
- [x] No fabricated expert affiliations
- [x] No MARL misrepresentation (centralised PPO correctly described)
- [x] No Rossi TGN misrepresentation (GRU+GAT described accurately)
- [x] No "actuated" or "static-GNN" baseline claims
- [x] No "15–25% predicted" result — only "31.4% measured in simulation"
- [x] No future-tense implementation claims
- [x] No IR-phase language
- [x] Negative results (starvation, flat learning curve, MLP≈TGNN) reported
- [x] p=0.062 not over-claimed as significant
- [x] Simulation-only scope stated throughout

---

## Summary

`FINAL_FYP_REPORT_PUKAR_CHALISE.docx` is **submission-ready subject to the 8 mandatory checklist items above**.

The document is technically accurate against all verified source files, internally consistent, academically defensible, and APU-structured. The primary remaining gap is the set of architectural and dashboard diagrams (Figures 4.1–4.5) which require user action, and the two APU administrative forms (Declaration + Library) which must be physically inserted.

All verified numbers are correct. No information was fabricated. Negative results are reported honestly. The research gap, MARL distinction, and TGN architecture distinction are all correctly stated.
