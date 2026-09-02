"""Page 5 — Failure Analysis"""
import streamlit as st
import pandas as pd
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared import inject_css

st.set_page_config(page_title="Failure Analysis · Kathmandu Smart Traffic",
                   page_icon="⚠️", layout="wide")
inject_css()

st.title("⚠️ What Went Wrong? — Honest Failure Analysis")
st.markdown(
    "A strong research project **doesn't hide problems** — it finds and "
    "explains them honestly. Two failures were discovered when the AI ran "
    "for 5 hours (much longer than the 50-minute training episodes)."
)

st.markdown("""
<div class="info-box">
<b>How were these found?</b> The stall-detection monitor built into the live dashboard
flagged abnormal junction behaviour. Phase-history analysis scripts then identified the
exact mechanism. This demonstrates the value of building monitoring tools alongside the AI.
</div>
""", unsafe_allow_html=True)

st.divider()

# ── Failure 1 ─────────────────────────────────────────────────────────────────
st.markdown("## ❌ Failure 1: Junction 8 — One road approach starved of green time")

col1, col2 = st.columns([3, 2])
with col1:
    st.markdown("""
**What happened:**
Junction 8 has three road approaches. The AI concentrated **89% of green time**
on two of them, leaving the third (Approach C) with only **3% of green time**.
The fixed-timer plan gives each approach a fair share (~44–47%).

**Result:** Vehicles on Approach C started building up from **4 min 35 sec** into
the simulation. By **28 min 25 sec** the queue became permanent — uncleared for
the remaining 4+ hours.

**Why:** The AI was trained to minimise total waiting time. Approaches A and B
had more vehicles, so serving them gave bigger reward reductions.
Approach C was deprioritised indefinitely.
""")
with col2:
    st.dataframe(pd.DataFrame({
        "Approach":               ["A + B (served well)", "C (starved)"],
        "AI green time":          ["89.0%", "3.0%"],
        "Fixed-timer green time": ["44.5%", "47.2%"],
        "Longest gap between greens": ["< 3 min", "12.8 min (AI) vs 1.6 min (fixed)"],
        "Outcome":                ["Normal flow", "Permanent blockage from 28:25"],
    }), use_container_width=True, hide_index=True)

st.divider()

# ── Failure 2 ─────────────────────────────────────────────────────────────────
st.markdown("## ❌ Failure 2: Junction 11 — One movement never given green")

col1, col2 = st.columns([3, 2])
with col1:
    st.markdown("""
**What happened:**
Junction 11 has a specific phase (Phase 8) that gives green to a
straight-through movement. The AI selected this phase **zero times**
across the entire 5-hour run. The fixed-timer selected it 660 times.

**Result:** Two vehicles (`veh_3074`, `veh_9370`) needed this phase to pass.
They arrived at ~2:36 and ~9:43 into the simulation and waited until the
end — over 4 hours — without ever receiving a green light.

**Confirmed:** This is NOT caused by Junction 8's blockage (J11 stalled
22 minutes *before* J8's permanent failure, and neither vehicle's route
passes through J8).
""")
with col2:
    st.dataframe(pd.DataFrame({
        "":                   ["AI (smart)", "Fixed Timer"],
        "Phase 8 selections": ["0 of 3,600 steps (0%)", "660 of 3,600 steps (18.3%)"],
        "Green windows":      ["0",          "180 windows (~20s each)"],
        "Total green time":   ["0 seconds",  "3,300 seconds"],
        "Outcome":            ["Permanent blockage", "All vehicles cleared"],
    }), use_container_width=True, hide_index=True)

st.divider()

# ── Root cause and fix ────────────────────────────────────────────────────────
st.markdown("## 🔧 Why Does This Happen and How to Fix It?")

col1, col2 = st.columns(2)
with col1:
    st.markdown("""
**Root cause — same defect, different severity:**

Both failures stem from one problem: the AI has **no minimum-service guarantee**.
It was trained to minimise total waiting time — so it greedily serves whichever
approaches have the most vehicles. Low-traffic phases can be deprioritised
indefinitely, which is operationally unsafe.

This is similar to a doctor who only treats the sickest patients and eventually
leaves minor cases untreated until they become serious.
""")
with col2:
    st.markdown("""
**Two concrete fixes (either would resolve both failures):**

**Option A — Action masking with phase-recency constraint:**
Force the AI to select any phase not served in the last ~10 minutes.
The code stub is in `env/sumo_env.py`. Requires switching to
`sb3-contrib MaskablePPO`.

**Option B — Fairness reward term:**
Add a small penalty proportional to how long since each phase was
last selected. This creates a gradient toward periodic phase rotation
without redesigning the architecture.

✅ **Note:** The fairness constraint is now active in `scripts/demo_web.py`
for the live dashboard demonstration.
""")

st.divider()

# ── Short vs long horizon comparison ─────────────────────────────────────────
st.markdown("## 📊 Short vs Long Simulation — A Reversal of Results")
st.markdown("""
The AI wins at 50 minutes (its training length) but loses at 5 hours:
""")
horizon_df = pd.DataFrame({
    "Evaluation horizon":             ["50 minutes (training length)", "5 hours (extended diagnostic)"],
    "AI (smart) vehicles arrived":    ["~1,132 (+9% vs fixed)",         "964"],
    "Fixed-timer vehicles arrived":   ["~1,038 (baseline)",             "1,117 (+16% more than AI)"],
    "Winner":                         ["✅ AI",                          "❌ Fixed Timer"],
    "Why":                            ["AI trained for this horizon",    "Starvation failures accumulate"],
})
st.dataframe(horizon_df, use_container_width=True, hide_index=True)

st.markdown("""
<div class="warn-box">
<b>Key takeaway:</b> The 31.4% improvement is genuine and correctly reported for
50-minute episodes. The starvation finding does not invalidate this result —
it identifies a specific limitation that must be addressed before the system
could run continuously (24/7) in the real world. Both findings are reported
honestly because that is what academic integrity requires.
</div>
""", unsafe_allow_html=True)
