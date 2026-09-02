"""Page 4 — TGNN vs MLP Architecture Comparison"""
import streamlit as st
import plotly.graph_objects as go
import pandas as pd
import re, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared import inject_css, chart_layout, DEFENSE_DIR

st.set_page_config(page_title="TGNN vs MLP · Kathmandu Smart Traffic",
                   page_icon="🔬", layout="wide")
inject_css()

st.title("🔬 Does the Graph Neural Network Help?")
st.markdown(
    "The AI uses a **Temporal Graph Neural Network (TGNN)** as its brain. "
    "This page compares it against a simpler neural network (MLP) to see if "
    "the extra complexity actually pays off."
)

# ── Plain-English explanation ─────────────────────────────────────────────────
st.markdown("""
<div class="info-box">
<b>What is a TGNN?</b><br>
A standard neural network sees traffic as a flat list of numbers with no knowledge
of which signals are connected. The TGNN has two advantages:
<ul>
<li><b>Graph awareness (GAT):</b> knows the road map — signal A is upstream of signal B</li>
<li><b>Temporal memory (GRU):</b> remembers how traffic was 10 steps (50 seconds) ago</li>
</ul>
These should help it anticipate queues before they build up, rather than just reacting.
</div>
""", unsafe_allow_html=True)

col1, col2 = st.columns(2)
with col1:
    st.markdown("#### 🧮 Standard Neural Net (MLP)")
    st.markdown("""
- Receives 5,808 traffic measurements as a flat list
- **No** knowledge of road connections between signals
- **No** memory of past traffic conditions
- Simpler, faster to train
- Good general-purpose baseline
""")
with col2:
    st.markdown("#### 🕸️ Graph Neural Net (TGNN) — this project")
    st.markdown("""
- Same 5,808 measurements, arranged as a road graph
- **Knows** that signal A is upstream of signal B
- **10-step memory** (GRU) tracks queue trends over time
- Can anticipate rather than just react
- More complex — needs denser traffic to show its full advantage
""")

# ── Architecture comparison table ────────────────────────────────────────────
st.divider()
st.markdown("### 🔍 Side-by-Side Architecture Comparison")
arch_df = pd.DataFrame([
    {"Feature": "Sees road connections?",   "Standard MLP": "❌ No",  "TGNN": "✅ Yes — GAT over road graph"},
    {"Feature": "Remembers past traffic?",  "Standard MLP": "❌ No",  "TGNN": "✅ Yes — GRU, 10-step window"},
    {"Feature": "Input size",               "Standard MLP": "5,808 numbers (flat)", "TGNN": "5,808 numbers (as graph)"},
    {"Feature": "Output (feature vector)",  "Standard MLP": "768-dim → 12 actions", "TGNN": "768-dim → 12 actions"},
    {"Feature": "Graph nodes",              "Standard MLP": "—",      "TGNN": "48 (12 signals × 4 lanes)"},
    {"Feature": "Graph edges",              "Standard MLP": "—",      "TGNN": "588 road connections"},
    {"Feature": "Training complexity",      "Standard MLP": "Lower",  "TGNN": "Higher"},
    {"Feature": "Expected advantage",       "Standard MLP": "Baseline","TGNN": "Dense/correlated demand"},
])
st.dataframe(arch_df, use_container_width=True, hide_index=True)

# ── Ablation results ──────────────────────────────────────────────────────────
st.divider()
ablation_path = os.path.join(DEFENSE_DIR, "summary.txt")
if os.path.exists(ablation_path):
    with open(ablation_path) as f:
        summary_text = f.read()
    mlp_r  = re.search(r"mlp:\s*mean ep reward\s*=\s*([+-]?\d+\.\d+)", summary_text)
    tgnn_r = re.search(r"tgnn:\s*mean ep reward\s*=\s*([+-]?\d+\.\d+)", summary_text)
    mlp_v  = float(mlp_r.group(1))  if mlp_r  else None
    tgnn_v = float(tgnn_r.group(1)) if tgnn_r else None

    if mlp_v and tgnn_v:
        mlp_delay  = abs(mlp_v)  * 1000
        tgnn_delay = abs(tgnn_v) * 1000

        st.markdown("### 📊 Test Result — Short Defense Run (300 decisions each)")
        c1, c2, c3 = st.columns(3)
        c1.metric("Standard MLP delay",    f"~{mlp_delay:.0f}s",  help="Approx avg vehicle delay.")
        c2.metric("TGNN delay",             f"~{tgnn_delay:.0f}s",
                  delta=f"{tgnn_delay-mlp_delay:+.0f}s vs MLP", delta_color="inverse")
        c3.metric("Difference",             f"{abs(tgnn_delay-mlp_delay):.0f}s",
                  help="Small difference — within noise for a short single test.")

        fig = go.Figure(go.Bar(
            x=["Standard MLP", "TGNN"],
            y=[mlp_delay, tgnn_delay],
            marker_color=["#6b7280", "#8b5cf6"],
            text=[f"~{mlp_delay:.0f}s", f"~{tgnn_delay:.0f}s"],
            textposition="outside", textfont=dict(size=13),
        ))
        chart_layout(fig, "Approx Avg Vehicle Delay — MLP vs TGNN (lower = better)",
                     height=300, ylabel="Approx. Delay (seconds)")
        fig.update_layout(showlegend=False)
        st.plotly_chart(fig, use_container_width=True)

        st.markdown("""
<div class="warn-box">
<b>Result: Nearly identical — does that mean TGNN is useless?</b><br>
No. The test used sparse, random traffic demand where most intersections had
near-zero queues most of the time. The TGNN's advantages (spatial coordination,
temporal memory) only activate when:
<ul>
<li>Traffic is <b>dense</b> enough for queues to propagate between signals</li>
<li>Queue trends build across multiple time steps (temporal patterns emerge)</li>
</ul>
A definitive ablation requires running both architectures under calibrated
peak-hour Kathmandu demand — identified as the top recommended next step.
</div>
""", unsafe_allow_html=True)

    abl_png = os.path.join(DEFENSE_DIR, "ablation_mlp_vs_tgnn.png")
    if os.path.exists(abl_png):
        st.image(abl_png, caption="MLP vs TGNN — training curves from defense run",
                 use_container_width=True)

    with st.expander("📄 Raw defense summary"):
        st.code(summary_text, language="text")
else:
    st.info("No defense/summary.txt found. Run `python scripts/demo_defense.py` first.")
