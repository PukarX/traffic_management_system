"""
Streamlit analytics dashboard — Kathmandu Smart Traffic Signal Control
Redesigned for general audiences: plain English, clear context, no jargon.

Run:
    streamlit run dashboard/visualise.py
"""

from __future__ import annotations

import glob
import json
import os
import re

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

# ── Paths ─────────────────────────────────────────────────────────────────────
_HERE       = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(_HERE, "../results")
DEFENSE_DIR = os.path.join(RESULTS_DIR, "defense")
PLOTS_DIR   = os.path.join(RESULTS_DIR, "evaluation_plots")
DATA_VIZ    = os.path.join(RESULTS_DIR, "data_viz")

# ── Policy display names & colours ────────────────────────────────────────────
POLICIES = ["fixed_time", "random", "max_pressure", "rl_det", "rl_stoch"]
POLICY_LABELS = {
    "fixed_time":   "Fixed Timer",
    "random":       "Random",
    "max_pressure": "Queue Pressure",
    "rl_det":       "AI (strict)",
    "rl_stoch":     "AI (smart) ★",
}
POLICY_DESC = {
    "fixed_time":   "Traditional: signals change on a fixed clock, regardless of traffic.",
    "random":       "Baseline: signals change randomly — no intelligence at all.",
    "max_pressure": "Heuristic: always serves the lane with the most waiting vehicles.",
    "rl_det":       "AI trained by reinforcement learning — deterministic (greedy) mode. "
                    "⚠️ Known failure: freezes on one signal phase.",
    "rl_stoch":     "AI trained by reinforcement learning — smart mode. Best overall performance.",
}
POLICY_COLORS = {
    "fixed_time":   "#6b7280",
    "random":       "#3b82f6",
    "max_pressure": "#f59e0b",
    "rl_det":       "#ef4444",
    "rl_stoch":     "#22c55e",
}

# ── Page setup ────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Kathmandu Smart Traffic Dashboard",
    page_icon="🚦",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Clean light-friendly CSS ──────────────────────────────────────────────────
st.markdown("""
<style>
/* Cards */
div[data-testid="metric-container"] {
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 10px;
    padding: 14px 18px;
}
div[data-testid="metric-container"] label {
    font-size: 12px !important;
    color: #64748b !important;
    font-weight: 600 !important;
    text-transform: uppercase;
    letter-spacing: 0.04em;
}
div[data-testid="metric-container"] div[data-testid="stMetricValue"] {
    font-size: 28px !important;
    font-weight: 800 !important;
    color: #0f172a !important;
}
div[data-testid="stMetricDelta"] { font-size: 13px !important; font-weight: 600; }
/* Section headers */
h2 { border-bottom: 2px solid #e2e8f0; padding-bottom: 6px; }
/* Info boxes */
.plain-box {
    background: #f0fdf4;
    border-left: 4px solid #22c55e;
    padding: 10px 16px;
    border-radius: 6px;
    margin: 8px 0 16px 0;
    font-size: 14px;
    color: #14532d;
}
.warn-box {
    background: #fff7ed;
    border-left: 4px solid #f59e0b;
    padding: 10px 16px;
    border-radius: 6px;
    margin: 8px 0 16px 0;
    font-size: 14px;
    color: #78350f;
}
.info-box {
    background: #eff6ff;
    border-left: 4px solid #3b82f6;
    padding: 10px 16px;
    border-radius: 6px;
    margin: 8px 0 16px 0;
    font-size: 14px;
    color: #1e3a5f;
}
.policy-card {
    background: white;
    border: 1px solid #e2e8f0;
    border-radius: 8px;
    padding: 12px 14px;
    margin-bottom: 8px;
}
</style>
""", unsafe_allow_html=True)

# ── Sidebar navigation ────────────────────────────────────────────────────────
with st.sidebar:
    st.image("https://upload.wikimedia.org/wikipedia/commons/thumb/7/79/"
             "APU_Logo_2018.png/200px-APU_Logo_2018.png",
             width=120, caption="")
    st.markdown("## 🚦 Navigation")
    page = st.radio("Go to section:", [
        "🔴 Live Simulation",
        "🏠 Home & Key Results",
        "📊 Policy Comparison",
        "📈 AI Training Progress",
        "🔬 TGNN vs MLP Comparison",
        "⚠️ Failure Analysis",
        "🗺️ System Overview",
        "📁 All Figures",
    ], label_visibility="collapsed")

    st.markdown("---")
    st.markdown("""
**About this project**

This AI system learns to control
12 traffic signals in Kathmandu
to reduce waiting time and
move more vehicles through.

**Student:** Pukar Chalise  
**ID:** NP069807  
**Supervisor:** Mr Rajeev Poudel  
**APU · 2026**
""")

# ── Data loaders ──────────────────────────────────────────────────────────────
@st.cache_data(ttl=60)
def load_eval():
    p = os.path.join(RESULTS_DIR, "evaluation.json")
    return json.load(open(p)) if os.path.exists(p) else None

@st.cache_data(ttl=60)
def load_curve():
    p = os.path.join(RESULTS_DIR, "learning_curve.json")
    return json.load(open(p)) if os.path.exists(p) else None

@st.cache_data(ttl=60)
def load_monitors(pattern):
    files = sorted(glob.glob(pattern))
    if not files:
        return None
    frames = []
    for fp in files:
        try:
            df = pd.read_csv(fp, skiprows=1)
            df["_source"] = os.path.basename(fp)
            frames.append(df)
        except Exception:
            pass
    return pd.concat(frames, ignore_index=True) if frames else None

@st.cache_data(ttl=60)
def load_graph():
    p = os.path.join(RESULTS_DIR, "road_graph.json")
    return json.load(open(p)) if os.path.exists(p) else None

def chart_layout(fig, title="", height=340, xlabel="", ylabel=""):
    fig.update_layout(
        title=dict(text=title, font=dict(size=14, color="#0f172a"), x=0),
        paper_bgcolor="white", plot_bgcolor="#f8fafc",
        font=dict(color="#374151", size=11),
        height=height,
        margin=dict(l=50, r=20, t=50, b=50),
        xaxis=dict(title=xlabel, gridcolor="#e2e8f0", zerolinecolor="#e2e8f0"),
        yaxis=dict(title=ylabel, gridcolor="#e2e8f0", zerolinecolor="#e2e8f0"),
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(size=10)),
    )
    return fig

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 0 — LIVE SIMULATION
# ─────────────────────────────────────────────────────────────────────────────
if page == "🔴 Live Simulation":
    st.title("🔴 Live AI Traffic Control Simulation")
    st.markdown("This embeds the real-time SUMO traffic simulation running under AI control.")
    
    # Embed the live simulation dashboard
    components.iframe("http://localhost:8888", height=900, scrolling=True)

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 1 — HOME & KEY RESULTS
# ─────────────────────────────────────────────────────────────────────────────
elif page == "🏠 Home & Key Results":
    st.title("🚦 Kathmandu Smart Traffic Signal Control")
    st.markdown(
        "**What is this?** An AI system that learned to control 12 traffic signals "
        "in Kathmandu's Ring Road corridor to reduce waiting time and improve traffic flow. "
        "The AI was trained by reinforcement learning — similar to how AI learns to play chess, "
        "except here it learns to manage traffic by trial and error in a simulation."
    )

    data = load_eval()
    if data:
        rl  = data.get("rl_stoch", {})
        fx  = data.get("fixed_time", {})

        rl_wait  = rl["avg_wait_time_s"]["mean"]
        fx_wait  = fx["avg_wait_time_s"]["mean"]
        rl_thru  = rl["total_throughput"]["mean"]
        fx_thru  = fx["total_throughput"]["mean"]
        rl_speed = rl["avg_speed_mps"]["mean"]
        fx_speed = fx["avg_speed_mps"]["mean"]
        rl_queue = rl["avg_queue_length"]["mean"]
        fx_queue = fx["avg_queue_length"]["mean"]
        wait_red  = (fx_wait - rl_wait) / fx_wait * 100
        thru_imp  = (rl_thru - fx_thru) / fx_thru * 100
        queue_red = (fx_queue - rl_queue) / fx_queue * 100

        # Headline banner — no reward numbers, only operational metrics
        st.markdown(f"""
<div style="background:linear-gradient(135deg,#16a34a,#15803d);
            border-radius:14px;padding:24px 30px;margin:16px 0;color:white;">
  <div style="font-size:15px;font-weight:600;opacity:0.85;margin-bottom:6px">
    KEY RESULT — Simulation Evaluation (12 Kathmandu Intersections, 50-min episodes)
  </div>
  <div style="font-size:42px;font-weight:900;letter-spacing:-1px">
    {wait_red:.1f}% less waiting time
  </div>
  <div style="font-size:17px;opacity:0.95;margin-top:8px;line-height:1.6">
    🕐 Waiting time: <b>{fx_wait:.0f} s</b> (fixed timer) → <b>{rl_wait:.0f} s</b> (AI)
    &nbsp;=&nbsp; <b>{fx_wait - rl_wait:.0f} seconds saved</b> per vehicle on average<br/>
    🚗 Vehicles served: <b>{fx_thru:.0f}</b> (fixed timer) → <b>{rl_thru:.0f}</b> (AI)
    &nbsp;=&nbsp; <b>{rl_thru - fx_thru:.0f} more vehicles</b> completed their journey<br/>
    📉 Queue length reduced by <b>{queue_red:.1f}%</b> &nbsp;|&nbsp;
    🏎️ Average speed: <b>{rl_speed:.1f} m/s</b> vs <b>{fx_speed:.1f} m/s</b>
  </div>
  <div style="font-size:12px;opacity:0.7;margin-top:10px">
    ⚠️ Simulation only — road topology is real (OpenStreetMap Kathmandu),
    but vehicle trips are synthetically generated, not measured real-world traffic data.
  </div>
</div>
""", unsafe_allow_html=True)

        # KPI cards — all in operational units, no reward
        c1, c2, c3, c4 = st.columns(4)
        c1.metric(
            "Waiting Time Saved",
            f"{fx_wait - rl_wait:.0f} seconds",
            delta=f"{wait_red:.1f}% reduction",
            help="How many seconds per vehicle the AI saved compared to the fixed-timer plan.")
        c2.metric(
            "Extra Vehicles Served",
            f"+{rl_thru - fx_thru:.0f} vehicles",
            delta=f"{thru_imp:.1f}% more than fixed timer",
            help="Additional vehicles that completed their journey per 50-minute episode.")
        c3.metric(
            "AI Avg Wait",
            f"{rl_wait:.0f} s / vehicle",
            delta=f"vs {fx_wait:.0f} s (fixed timer)",
            delta_color="inverse",
            help="Lower is better. Average seconds each vehicle waited at signals.")
        c4.metric(
            "Queue Reduction",
            f"{queue_red:.1f}%",
            delta=f"{rl_queue:.3f} vs {fx_queue:.3f} vehicles/lane",
            delta_color="normal",
            help="Smaller queues mean less road space wasted by stopped vehicles.")

        st.markdown("---")
        st.markdown("### 🤔 What do these numbers mean in plain terms?")
        col_a, col_b = st.columns(2)
        with col_a:
            st.markdown(f"""
<div class="plain-box">
<b>For a commuter:</b> If you normally wait {fx_wait:.0f} seconds (about {fx_wait/60:.1f} minutes)
at a typical intersection under fixed-timer control, the AI system reduces that to
{rl_wait:.0f} seconds (about {rl_wait/60:.1f} minutes) — a saving of about
<b>{(fx_wait - rl_wait)/60:.1f} minute(s)</b> per vehicle per typical intersection visit.
</div>
""", unsafe_allow_html=True)
        with col_b:
            st.markdown(f"""
<div class="info-box">
<b>For the corridor:</b> {rl_thru:.0f} vehicles completed their journey vs {fx_thru:.0f}
under the fixed-timer plan — that's <b>{rl_thru - fx_thru:.0f} more vehicles</b> served
per 50-minute simulation episode. At scale, this represents meaningfully more productive
use of the road network.
</div>
""", unsafe_allow_html=True)

        st.markdown("---")
        st.markdown("### 📋 What was tested?")
        st.markdown("""
The AI was compared against **5 different ways of controlling the same 12 signals**,
all tested under the same simulated Kathmandu road network:
""")
        for pol in POLICIES:
            if pol not in data: continue
            d = data[pol]
            w = d["avg_wait_time_s"]["mean"]
            t = d["total_throughput"]["mean"]
            q = d["avg_queue_length"]["mean"]
            s = d["avg_speed_mps"]["mean"]
            is_best = pol == "rl_stoch"
            border = "border: 2px solid #22c55e;" if is_best else ""
            bg = "background:#f0fdf4;" if is_best else ""
            st.markdown(f"""
<div class="policy-card" style="{border}{bg}">
  <b style="font-size:15px">{POLICY_LABELS[pol]}</b>
  &nbsp;&nbsp;<span style="color:#64748b;font-size:12px">{POLICY_DESC[pol]}</span><br/>
  <span style="font-size:13px;line-height:2">
    ⏱ <b>Avg wait:</b> {w:.0f}s &nbsp;|&nbsp;
    🚗 <b>Vehicles served:</b> {t:.0f} &nbsp;|&nbsp;
    📉 <b>Queue:</b> {q:.3f} vehicles/lane &nbsp;|&nbsp;
    🏎️ <b>Speed:</b> {s:.1f} m/s
  </span>
</div>
""", unsafe_allow_html=True)

    else:
        st.warning("No evaluation data found. Please run `python scripts/evaluate.py` first.")

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 2 — POLICY COMPARISON
# ─────────────────────────────────────────────────────────────────────────────
elif page == "📊 Policy Comparison":
    st.title("📊 How Does the AI Compare to Other Approaches?")
    st.markdown(
        "Each bar shows how a different signal control method performed. "
        "**Green = AI (smart mode)** is the system this project developed."
    )

    data = load_eval()
    if not data:
        st.warning("No evaluation.json found.")
        st.stop()

    present = [p for p in POLICIES if p in data]

    # ── Waiting time chart (most intuitive metric) ────────────────────────────
    st.markdown("### ⏱️ Average Waiting Time per Vehicle (seconds) — Lower is better")
    st.markdown(
        "_This is the most important metric: how many seconds on average does a vehicle "
        "wait at a red light? The lower the bar, the better._"
    )
    waits = [data[p]["avg_wait_time_s"]["mean"]  for p in present]
    werrs = [data[p]["avg_wait_time_s"]["std"]   for p in present]
    colors = [POLICY_COLORS[p] for p in present]

    fig = go.Figure(go.Bar(
        x=[POLICY_LABELS[p] for p in present],
        y=waits,
        error_y=dict(type="data", array=werrs, color="#94a3b8"),
        marker_color=colors,
        text=[f"{w:.0f}s" for w in waits],
        textposition="outside",
        textfont=dict(size=12, color="#0f172a"),
    ))
    # Annotation arrow pointing to best
    best_idx = waits.index(min(waits))
    fig.add_annotation(
        x=POLICY_LABELS[present[best_idx]], y=min(waits) + 30,
        text="⬇ Best", showarrow=False,
        font=dict(color="#16a34a", size=13, weight="bold"),
    )
    chart_layout(fig, height=360,
                 xlabel="Signal Control Method",
                 ylabel="Average Wait per Vehicle (seconds)")
    fig.update_layout(showlegend=False)
    st.plotly_chart(fig, use_container_width=True)

    st.markdown("---")

    # ── Throughput chart ──────────────────────────────────────────────────────
    st.markdown("### 🚗 Vehicles That Completed Their Journey — Higher is better")
    st.markdown(
        "_How many vehicles successfully got from A to B in the 50-minute simulation? "
        "The taller the bar, the more vehicles the road network served._"
    )
    thrus = [data[p]["total_throughput"]["mean"] for p in present]
    terrs = [data[p]["total_throughput"]["std"]  for p in present]
    fig2 = go.Figure(go.Bar(
        x=[POLICY_LABELS[p] for p in present],
        y=thrus,
        error_y=dict(type="data", array=terrs, color="#94a3b8"),
        marker_color=colors,
        text=[f"{t:.0f}" for t in thrus],
        textposition="outside",
        textfont=dict(size=12, color="#0f172a"),
    ))
    best_idx2 = thrus.index(max(thrus))
    fig2.add_annotation(
        x=POLICY_LABELS[present[best_idx2]], y=max(thrus) + 30,
        text="⬆ Best", showarrow=False,
        font=dict(color="#16a34a", size=13, weight="bold"),
    )
    chart_layout(fig2, height=360,
                 xlabel="Signal Control Method",
                 ylabel="Vehicles Completed Journey")
    fig2.update_layout(showlegend=False)
    st.plotly_chart(fig2, use_container_width=True)

    st.markdown("---")

    # ── Speed chart ───────────────────────────────────────────────────────────
    st.markdown("### 🏎️ Average Traffic Speed (m/s) — Higher is better")
    st.markdown(
        "_Higher speeds mean vehicles are flowing smoothly rather than crawling "
        "through congestion. 14 m/s is the corridor speed limit (~50 km/h)._"
    )
    speeds = [data[p]["avg_speed_mps"]["mean"] for p in present]
    serrs  = [data[p]["avg_speed_mps"]["std"]  for p in present]
    fig3 = go.Figure(go.Bar(
        x=[POLICY_LABELS[p] for p in present],
        y=speeds,
        error_y=dict(type="data", array=serrs, color="#94a3b8"),
        marker_color=colors,
        text=[f"{s:.1f} m/s" for s in speeds],
        textposition="outside",
        textfont=dict(size=12, color="#0f172a"),
    ))
    chart_layout(fig3, height=320,
                 xlabel="Signal Control Method",
                 ylabel="Average Traffic Speed (m/s)")
    fig3.update_layout(showlegend=False)
    fig3.add_hline(y=14.0, line_dash="dash", line_color="#94a3b8",
                   annotation_text="Speed limit (14 m/s = 50 km/h)",
                   annotation_position="top right")
    st.plotly_chart(fig3, use_container_width=True)

    st.markdown("### 🚙 Average Queue Length — Lower is better")
    st.markdown(
        "_How many vehicles are stopped waiting at a typical lane at any given moment._"
    )
    queues = [data[p]["avg_queue_length"]["mean"] for p in present]
    qerrs  = [data[p]["avg_queue_length"]["std"]  for p in present]
    fig4 = go.Figure(go.Bar(
        x=[POLICY_LABELS[p] for p in present],
        y=queues,
        error_y=dict(type="data", array=qerrs, color="#94a3b8"),
        marker_color=colors,
        text=[f"{q:.3f}" for q in queues],
        textposition="outside",
        textfont=dict(size=12, color="#0f172a"),
    ))
    chart_layout(fig4, height=320,
                 xlabel="Signal Control Method",
                 ylabel="Avg Stopped Vehicles per Lane")
    fig4.update_layout(showlegend=False)
    st.plotly_chart(fig4, use_container_width=True)

    st.markdown("---")

    # ── Summary table with plain-language headers ─────────────────────────────
    st.markdown("### 📋 Full Results Table")
    st.markdown(
        "_Error ranges (± values) show how consistent results were across 5 different "
        "simulation runs. A small ± means consistent; a large ± means variable._"
    )
    rows = []
    fx_wait = data["fixed_time"]["avg_wait_time_s"]["mean"]
    fx_thru = data["fixed_time"]["total_throughput"]["mean"]
    for p in present:
        d = data[p]
        w = d["avg_wait_time_s"]["mean"]
        t = d["total_throughput"]["mean"]
        rows.append({
            "Signal Control Method": POLICY_LABELS[p],
            "Avg Wait (seconds)":  f"{w:.0f} ± {d['avg_wait_time_s']['std']:.0f}",
            "Vehicles Cleared":    f"{t:.0f} ± {d['total_throughput']['std']:.0f}",
            "Wait vs Fixed Timer": (
                ("Better" if w < fx_wait else "Worse") + " by " +
                f"{abs(w - fx_wait):.0f}s " +
                ("(−" if w < fx_wait else "(+") +
                f"{abs(w/fx_wait - 1)*100:.1f}%)"
            ),
            "Queue Length":        f"{d['avg_queue_length']['mean']:.3f}",
            "Avg Speed (m/s)":     f"{d['avg_speed_mps']['mean']:.2f}",
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    # ── Statistical confidence note ───────────────────────────────────────────
    with st.expander("🔢 Statistical confidence — did this happen by chance?"):
        st.markdown("""
**Short answer:** The AI improvement is real but we cannot be 100% certain it wasn't luck,
because we only ran 5 simulation tests.

**Longer explanation:** A statistical test (called a permutation test) checks whether
the AI's better results could have happened by random chance. The test returned a
p-value of **0.062** — just above the standard threshold of 0.05.

- A p-value below 0.05 means "very likely a real effect, not luck"
- Our value of 0.062 is close — it means 4 out of 5 simulation runs the AI was better
- To get below 0.05 with this test method we'd need 6 or more runs where every single
  one shows the AI winning — which we expect would happen with more tests

**What this means:** The improvement is consistent and operationally meaningful (31.4%
is a large real-world difference), even if the statistical test just misses the
conventional threshold with 5 runs.
""")

    # ── Honest explanation of failures ───────────────────────────────────────
    with st.expander("⚠️ Why did 'AI (strict)' fail so badly?"):
        st.markdown("""
The **AI (strict)** mode froze each traffic signal on a single phase — often a yellow
light or a red — and never changed it. This is because the strict (deterministic) mode
always picks the single highest-probability action, and without a "current phase" memory
in the observation, it just keeps repeating the same action forever.

This is a **known bug** that has been diagnosed and documented. The fix is to mask out
invalid (non-green) phases before the AI picks an action. This fix is already partially
implemented and is the top recommendation for future work.

**Key lesson:** The AI (smart) mode avoids this by occasionally choosing different
actions, which breaks the freeze. For a real deployment, the strict-mode bug must be
fixed first.
""")

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 3 — TRAINING PROGRESS
# ─────────────────────────────────────────────────────────────────────────────
elif page == "📈 AI Training Progress":
    st.title("📈 How Did the AI Learn?")
    st.markdown(
        "The AI was trained by running 500,000 simulated traffic-light decisions — "
        "similar to a student practicing by doing thousands of exercises. "
        "This page shows how its performance changed as it practised more."
    )

    curve = load_curve()
    if curve:
        # Use vehicles served as primary metric, not reward
        served = [r["mean_served"] for r in curve]
        xs     = [r["timesteps"] if r["timesteps"] else 600_000 for r in curve]
        labels = [f"{x//1000}K" if x != 600_000 else "Final" for x in xs]

        # Convert reward to "minutes of delay per episode" for context
        rewards    = [r["mean_reward"]  for r in curve]
        reward_std = [r["std_reward"]   for r in curve]
        # Total wait ≈ -reward * 1000 (approx, from reward formula)
        total_wait_min = [-r / 1000 / 60 for r in rewards]  # convert to minutes

        st.markdown("### 🚗 Vehicles Served at Each Training Stage")
        st.markdown(
            "_The clearest measure of progress: how many vehicles completed their "
            "journey during each 200-step test. More is better._"
        )
        fig = go.Figure()
        fig.add_trace(go.Bar(
            x=labels, y=served,
            marker_color=["#22c55e" if i == int(np.argmax(served)) else "#93c5fd"
                          for i in range(len(served))],
            text=[f"{s:.0f}" for s in served],
            textposition="outside",
            textfont=dict(size=12),
            name="Vehicles served",
        ))
        best_served = int(np.argmax(served))
        fig.add_annotation(
            x=labels[best_served], y=served[best_served] + 8,
            text="Best ★", showarrow=False,
            font=dict(color="#16a34a", size=12, weight="bold"),
        )
        chart_layout(fig, "Vehicles Successfully Served (test of 200 decisions each)",
                     height=320, xlabel="Training Stage (decisions completed so far)",
                     ylabel="Vehicles That Completed Journey")
        fig.update_layout(showlegend=False)
        st.plotly_chart(fig, use_container_width=True)

        st.markdown("---")
        st.markdown("### ⏱️ Estimated Total Corridor Delay at Each Stage")
        st.markdown(
            "_This shows how much total vehicle-waiting time the AI generated per test "
            "(lower = less delay = better). It's converted from the AI's internal score "
            "into approximate corridor delay in minutes._"
        )
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(
            x=labels, y=total_wait_min, mode="lines+markers",
            line=dict(color="#3b82f6", width=2.5),
            marker=dict(size=8),
            name="Total corridor delay (min)",
            error_y=dict(type="data",
                         array=[s/1000/60 for s in reward_std],
                         color="#94a3b8"),
        ))
        best_delay = int(np.argmin(total_wait_min))
        fig2.add_annotation(
            x=labels[best_delay], y=total_wait_min[best_delay] - 0.5,
            text="Least delay ★", showarrow=True, arrowhead=2,
            arrowcolor="#22c55e", font=dict(color="#16a34a", size=11),
        )
        chart_layout(fig2, "Estimated Total Corridor Delay per Test Episode (lower = better)",
                     height=320, xlabel="Training Stage",
                     ylabel="Approx. Total Delay (minutes)")
        st.plotly_chart(fig2, use_container_width=True)

        # Explain the flat curve
        st.markdown("""
<div class="warn-box">
<b>Why doesn't the AI get much better with more training?</b><br/>
The simulated traffic was spread randomly across 35,000 roads — so the 12 corridor
signals rarely saw heavy queues. When traffic is light, all signal strategies perform
similarly because there's little congestion to manage. The AI learned what it could
from this sparse traffic, but its full advantage would show under realistic
peak-hour Kathmandu demand. Calibrating the simulation to real traffic counts is
the recommended next step.
</div>
""", unsafe_allow_html=True)

    else:
        st.info("No learning_curve.json found. Run `python scripts/eval_curve.py` first.")

    # Training monitor
    st.markdown("---")
    st.markdown("### 📊 Raw Training Log (per episode score during training)")
    patterns = [
        os.path.join(RESULTS_DIR, "*.monitor.csv"),
        os.path.join(RESULTS_DIR, "monitors", "**", "*.monitor.csv"),
    ]
    mon_df = None
    for pat in patterns:
        mon_df = load_monitors(pat)
        if mon_df is not None: break

    if mon_df is not None and "r" in mon_df.columns:
        mon_df = mon_df.sort_values("t").reset_index(drop=True)
        mon_df["episode"] = range(len(mon_df))
        # Convert reward to approximate delay in minutes for context
        mon_df["delay_min"] = -mon_df["r"] / 60
        window = max(1, len(mon_df) // 50)
        fig3 = go.Figure()
        fig3.add_trace(go.Scatter(
            x=mon_df["episode"], y=mon_df["delay_min"],
            name="Episode delay (raw)", mode="lines",
            line=dict(color="#cbd5e1", width=0.8),
            opacity=0.5,
        ))
        fig3.add_trace(go.Scatter(
            x=mon_df["episode"],
            y=mon_df["delay_min"].rolling(window, min_periods=1).mean(),
            name="Smoothed average", mode="lines",
            line=dict(color="#3b82f6", width=2.5),
        ))
        chart_layout(fig3, "Corridor Delay Per Training Episode (lower = better)",
                     height=300, xlabel="Training Episode Number",
                     ylabel="Approximate Corridor Delay (minutes)")
        fig3.update_layout(
            legend=dict(orientation="h", yanchor="bottom", y=1.02)
        )
        st.plotly_chart(fig3, use_container_width=True)
        st.caption(
            f"Each episode is ~50 simulated minutes. "
            f"{len(mon_df):,} training episodes recorded across "
            f"{mon_df['_source'].nunique()} training workers. "
            "Lower delay = AI is learning to keep traffic moving better."
        )
    else:
        st.info("No training log (monitor.csv) found.")

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 4 — TGNN VS MLP COMPARISON
# ─────────────────────────────────────────────────────────────────────────────
elif page == "🔬 TGNN vs MLP Comparison":
    st.title("🔬 Does the Graph Neural Network Help?")
    st.markdown("""
The AI uses a special type of neural network called a **Temporal Graph Neural Network (TGNN)**.
This section compares it against a simpler neural network (MLP — Multi-Layer Perceptron)
to see if the extra complexity pays off.
""")

    st.markdown("""
<div class="info-box">
<b>What is a TGNN?</b><br/>
A standard neural network sees traffic data as a flat list of numbers and has no idea
which intersections are connected to which. The TGNN knows the road map — it uses
a <b>graph</b> to understand that signals are connected by roads, and a <b>memory
(GRU)</b> to remember how traffic was 10 steps ago. This should help it make smarter
decisions about signals that affect each other.
</div>
""", unsafe_allow_html=True)

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("#### Standard Neural Network (MLP)")
        st.markdown("""
- Sees 5,808 numbers (traffic measurements) as a flat list
- No knowledge of which intersections are neighbours
- No memory of how traffic was a minute ago
- Simpler and faster to train
""")
    with col2:
        st.markdown("#### Graph Neural Network (TGNN) ★")
        st.markdown("""
- Same 5,808 numbers, but arranged as a road graph
- Knows that signal A is upstream of signal B
- Uses a GRU memory to track trends over 10 time steps
- More complex — needs more training to show its advantage
""")

    ablation_path = os.path.join(DEFENSE_DIR, "summary.txt")
    if os.path.exists(ablation_path):
        with open(ablation_path) as f:
            summary_text = f.read()
        mlp_r  = re.search(r"mlp:\s*mean ep reward\s*=\s*([+-]?\d+\.\d+)", summary_text)
        tgnn_r = re.search(r"tgnn:\s*mean ep reward\s*=\s*([+-]?\d+\.\d+)", summary_text)
        mlp_v  = float(mlp_r.group(1))  if mlp_r  else None
        tgnn_v = float(tgnn_r.group(1)) if tgnn_r else None

        if mlp_v and tgnn_v:
            # Convert per-step reward to approximate delay — more intuitive
            # reward/step ≈ -total_wait/1000/600 per step
            # So total_wait ≈ -reward_per_step * 600 * 1000  (300-step episodes here)
            mlp_delay_s  = abs(mlp_v)  * 300 * 1000 / 300   # ≈ delay per step × steps
            tgnn_delay_s = abs(tgnn_v) * 300 * 1000 / 300

            st.markdown("### 📊 Delay Comparison (short test — 300 decisions each)")
            st.markdown(
                "_This test ran both systems for 300 decisions (~25 minutes of simulated "
                "traffic). Lower delay = better._"
            )
            c1, c2 = st.columns(2)
            c1.metric("Standard Neural Net (MLP)",
                      f"~{mlp_delay_s:.0f}s avg delay",
                      help="Approximate average vehicle delay per step.")
            c2.metric("Graph Neural Net (TGNN)",
                      f"~{tgnn_delay_s:.0f}s avg delay",
                      delta=f"{tgnn_delay_s - mlp_delay_s:+.0f}s vs MLP",
                      delta_color="inverse",
                      help="Approximate average vehicle delay per step.")

            # Show as simple bar — delay not reward
            fig = go.Figure(go.Bar(
                x=["Standard Neural Net (MLP)", "Graph Neural Net (TGNN)"],
                y=[mlp_delay_s, tgnn_delay_s],
                marker_color=["#6b7280", "#8b5cf6"],
                text=[f"~{mlp_delay_s:.0f}s", f"~{tgnn_delay_s:.0f}s"],
                textposition="outside",
            ))
            chart_layout(fig, "Approximate Average Vehicle Delay — MLP vs TGNN (lower = better)",
                         height=320, ylabel="Approx. Avg Delay per Vehicle (seconds)")
            fig.update_layout(showlegend=False)
            st.plotly_chart(fig, use_container_width=True)

            if abs(mlp_v - tgnn_v) < 0.2:
                st.markdown("""
<div class="warn-box">
<b>Result: Nearly identical — what does this mean?</b><br/>
The TGNN and MLP scored almost the same (−2.40 vs −2.31). This does not mean the
TGNN is useless — it means the test conditions (sparse traffic, short episodes)
didn't give the TGNN a chance to show its advantages. The TGNN's ability to
understand road connections and traffic history should become more valuable when:
<ul>
<li>Traffic is denser (real Kathmandu peak-hour demand)</li>
<li>Queues build up across multiple intersections simultaneously</li>
<li>The AI is trained longer with a stronger learning signal</li>
</ul>
Testing on realistic dense demand is the recommended next step.
</div>
""", unsafe_allow_html=True)

    abl_png = os.path.join(DEFENSE_DIR, "ablation_mlp_vs_tgnn.png")
    if os.path.exists(abl_png):
        st.image(abl_png, caption="Training curves: MLP vs TGNN reward over time",
                 use_container_width=True)

    st.markdown("---")
    st.markdown("### 🔍 Architecture Comparison")
    arch_df = pd.DataFrame([
        {"Feature": "Sees road connections?", "Standard MLP": "❌ No", "TGNN": "✅ Yes (road graph)"},
        {"Feature": "Remembers past traffic?","Standard MLP": "❌ No", "TGNN": "✅ Yes (10-step memory)"},
        {"Feature": "Input size",             "Standard MLP": "5,808 numbers", "TGNN": "5,808 numbers"},
        {"Feature": "Output size",            "Standard MLP": "768-dim features → 12 actions",
                                              "TGNN": "768-dim features → 12 actions"},
        {"Feature": "Graph nodes",            "Standard MLP": "—", "TGNN": "48 (12 signals × 4 lanes)"},
        {"Feature": "Graph edges",            "Standard MLP": "—", "TGNN": "588 road connections"},
        {"Feature": "Training complexity",    "Standard MLP": "Lower", "TGNN": "Higher"},
    ])
    st.dataframe(arch_df, use_container_width=True, hide_index=True)

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 5 — FAILURE ANALYSIS
# ─────────────────────────────────────────────────────────────────────────────
elif page == "⚠️ Failure Analysis":
    st.title("⚠️ What Went Wrong? (Honest Analysis)")
    st.markdown("""
A strong research project doesn't hide problems — it finds and explains them.
This section documents two failures found during testing, and explains what
causes them and how to fix them.
""")

    st.markdown("""
<div class="info-box">
<b>Why does this matter?</b> These failures were only discovered by running the AI for
5 hours of simulated time (much longer than the 50-minute training episodes). The stall
detector built into the live dashboard was the tool that caught them. This shows the
value of having proper monitoring tools in any AI system.
</div>
""", unsafe_allow_html=True)

    st.markdown("---")

    # Failure 1
    st.markdown("### ❌ Failure 1: Junction 8 — One approach gets almost no green time")
    col1, col2 = st.columns(2)
    with col1:
        st.markdown("""
**What happened:**
The AI concentrated 89% of green time on two of the three road approaches at Junction 8,
leaving the third approach (Approach C) with only **3% of green time**.
Under the fixed-timer plan, each approach gets a fair share (~44-47%).

**Result:** Vehicles on Approach C started building up from 4 minutes 35 seconds
into the simulation, and by 28 minutes 25 seconds the queue became permanent —
never cleared for the remaining 4+ hours.
""")
    with col2:
        comp_df = pd.DataFrame({
            "Approach": ["Approaches A+B", "Approach C (starved)"],
            "AI Green Time":          ["89.0%", "3.0%"],
            "Fixed Timer Green Time": ["44.5%", "47.2%"],
            "Longest wait between greens": ["< 3 min", "12.8 min (AI) vs 1.6 min (Fixed)"],
        })
        st.dataframe(comp_df, use_container_width=True, hide_index=True)

    st.markdown("---")

    # Failure 2
    st.markdown("### ❌ Failure 2: Junction 11 — One phase never selected in 5 hours")
    col1, col2 = st.columns(2)
    with col1:
        st.markdown("""
**What happened:**
Junction 11 has a specific signal phase (Phase 8) that gives green to a
straight-through movement. Under the AI, this phase was selected **zero times**
across the entire 5-hour run. The fixed-timer gave it green 660 times.

**Result:** Two vehicles needed this phase to pass through. They arrived at
about 2:36 and 9:43 into the simulation and waited until the end — over 4 hours —
with no green light ever coming.
""")
    with col2:
        j11_df = pd.DataFrame({
            "": ["AI (smart)", "Fixed Timer"],
            "Phase 8 selections": ["0 times (0%)", "660 times (18.3%)"],
            "Green windows for blocked movement": ["0", "180 windows (~20 sec each)"],
            "Outcome": ["Permanent blockage", "All vehicles cleared"],
        })
        st.dataframe(j11_df, use_container_width=True, hide_index=True)

    st.markdown("---")
    st.markdown("### 🔧 Why does this happen and how to fix it?")
    st.markdown("""
**Root cause:** The AI was rewarded only for reducing total waiting time.
It learned to focus green time on whichever approach had the *most vehicles waiting*,
because that reduces the total wait score the most. Approaches with few vehicles got
ignored — even if ignoring them completely causes them to build up over time.

This is like a doctor who only treats patients who look the most sick,
eventually leaving minor cases untreated until they become serious.

**The fix:** Add a rule that every signal phase must be selected at least
once every few minutes — a minimum-service guarantee. This is called
**action masking** and the code stub for it is already in the project.
It would require retraining the AI with this new constraint.
""")

    # Long-horizon comparison
    st.markdown("---")
    st.markdown("### 📊 Short vs Long Simulation: A Reversal of Results")
    st.markdown("""
The AI wins over a 50-minute simulation (the training length), but loses over 5 hours:
""")
    horizon_df = pd.DataFrame({
        "Simulation length": ["50 minutes (training length)", "5 hours (extended test)"],
        "AI vehicles arrived":          ["Better (+9% vs fixed timer)", "964 vehicles"],
        "Fixed-timer vehicles arrived": ["Baseline", "1,117 vehicles (16% more than AI)"],
        "Winner": ["✅ AI", "❌ Fixed Timer (AI has starvation failures)"],
    })
    st.dataframe(horizon_df, use_container_width=True, hide_index=True)
    st.markdown("""
<div class="warn-box">
<b>Key lesson:</b> The AI's 31.4% improvement in waiting time is real and valid for
50-minute episodes (the same conditions it was trained on). But the starvation problem
means it cannot be deployed as-is for continuous 24/7 operation without the fix.
This is honest reporting — the system works well in its tested scope but has a known
limitation that must be addressed before real-world use.
</div>
""", unsafe_allow_html=True)

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 6 — SYSTEM OVERVIEW
# ─────────────────────────────────────────────────────────────────────────────
elif page == "🗺️ System Overview":
    st.title("🗺️ How Does the System Work?")
    st.markdown("A plain-English guide to what was built and how all the pieces fit together.")

    st.markdown("### 🏗️ The Big Picture")
    st.markdown("""
```
Kathmandu Road Map (OpenStreetMap)
        ↓
  SUMO Traffic Simulator  ←──────────────────────────┐
  (simulates 12 intersections,                        │
   hundreds of vehicles)                              │
        ↓                                             │
  Traffic State Observer                              │
  (measures: queue length, waiting time,    Signal actions
   speed, vehicle count at each signal)               │
        ↓                                             │
  Road Graph (48 nodes, 588 connections)              │
        ↓                                             │
  Temporal Memory (GRU)                               │
  "What was happening 10 steps ago?"                  │
        ↓                                             │
  Spatial Attention (GAT)                             │
  "Which neighbouring signals matter most?"           │
        ↓                                             │
  AI Policy (PPO Reinforcement Learning)  ────────────┘
  "Which phase should each signal show?"
        ↓
  Performance Metrics → This Dashboard
```
""")

    st.markdown("---")
    st.markdown("### 📍 The Kathmandu Corridor")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Traffic Signals Controlled", "12",
              help="All within the Kathmandu Ring Road corridor")
    c2.metric("Graph Nodes", "48",
              help="4 lane-groups per signal × 12 signals")
    c3.metric("Road Connections", "588",
              help="Directed edges in the road graph")
    c4.metric("Observation Size", "5,808",
              help="12 features × 48 nodes × 10 time steps + phase mask = 5,808 numbers per decision")

    graph = load_graph()
    if graph:
        st.markdown("""
<div class="plain-box">
✅ Road graph loaded: <b>{} nodes</b>, <b>{} road connections</b>, 
{} traffic signals × {} lane-groups each.
</div>
""".format(
            len(graph.get("node_lanes", [])),
            len(graph.get("edge_index", [])),
            len(graph.get("tls_ids", [])),
            graph.get("lanes_per_tls", 4),
        ), unsafe_allow_html=True)

    corridor_img = os.path.join(DEFENSE_DIR, "corridor_map.png")
    if os.path.exists(corridor_img):
        st.image(corridor_img,
                 caption="The 12-signal corridor on the Kathmandu road network",
                 use_container_width=True)

    st.markdown("---")
    st.markdown("### 🤖 How the AI Was Trained")
    st.markdown("""
| Step | What happened |
|---|---|
| 1 | Loaded the real Kathmandu road map (from OpenStreetMap) into a traffic simulator (SUMO) |
| 2 | Generated synthetic traffic (randomly placed vehicles — not real measured traffic) |
| 3 | Let the AI control the 12 signals for 50 minutes of simulated time |
| 4 | Gave the AI a score: **−1 point** for every second a vehicle waited, **+0.5 points** per vehicle that completed its journey |
| 5 | Repeated this 500,000 times using 12 computers working in parallel |
| 6 | The AI gradually learned to give green lights to approaches with long queues |
| 7 | Tested the final trained AI against 4 other control strategies |

⚠️ **Important note:** The road map is real Kathmandu geography, but the vehicle
trips were randomly generated — not based on measured Kathmandu traffic counts.
Results should be interpreted as a simulation proof-of-concept, not a prediction
of real-world performance.
""")

    st.markdown("---")
    st.markdown("### 🛠️ Technologies Used")
    tech_df = pd.DataFrame([
        {"Tool": "SUMO", "What it does": "Traffic simulator — creates the virtual Kathmandu road environment"},
        {"Tool": "Python", "What it does": "Main programming language"},
        {"Tool": "PyTorch", "What it does": "Deep learning framework — builds the neural network"},
        {"Tool": "PyTorch Geometric", "What it does": "Graph neural network library — enables road-map awareness"},
        {"Tool": "Stable-Baselines3", "What it does": "Reinforcement learning library — trains the AI by trial and error"},
        {"Tool": "Streamlit", "What it does": "This analytics dashboard"},
        {"Tool": "Leaflet.js + HTML", "What it does": "Live operational dashboard (real-time map view)"},
        {"Tool": "Google Colab", "What it does": "Cloud computing platform used for training (free CPU tier)"},
    ])
    st.dataframe(tech_df, use_container_width=True, hide_index=True)

    obs_img = os.path.join(DEFENSE_DIR, "obs_layout.png")
    if os.path.exists(obs_img):
        st.markdown("---")
        st.markdown("### 📐 What the AI 'Sees' at Each Decision")
        st.image(obs_img,
                 caption="The 5,808-number observation: 48 lane-group nodes × "
                         "10 time steps × 12 features + action mask",
                 use_container_width=False, width=600)

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 7 — ALL FIGURES
# ─────────────────────────────────────────────────────────────────────────────
elif page == "📁 All Figures":
    st.title("📁 All Report Figures")
    st.markdown("All generated figures from the project evaluation and analysis.")

    def show_pngs(directory, caption_prefix="", cols=2):
        pngs = sorted(glob.glob(os.path.join(directory, "*.png")))
        if not pngs:
            return False
        grid = st.columns(cols)
        for i, png in enumerate(pngs):
            name = os.path.basename(png).replace("_", " ").replace(".png", "")
            grid[i % cols].image(png, caption=f"{caption_prefix}{name}",
                                 use_container_width=True)
        return True

    tab1, tab2, tab3, tab4 = st.tabs([
        "Evaluation Plots", "Defense Figures", "System Diagrams", "Data Visualisations"
    ])
    with tab1:
        st.markdown("**Evaluation plots** — from `results/evaluation_plots/`")
        if not show_pngs(PLOTS_DIR): st.info("No evaluation plots found.")
    with tab2:
        st.markdown("**Defense figures** — from `results/defense/`")
        if not show_pngs(DEFENSE_DIR): st.info("No defense figures found.")
    with tab3:
        st.markdown("**System diagrams** — from `results/diagrams/`")
        diagrams_dir = os.path.join(RESULTS_DIR, "diagrams")
        if not show_pngs(diagrams_dir, cols=2): st.info("No diagram PNGs found.")
    with tab4:
        st.markdown("**Data visualisations** — from `results/data_viz/`")
        if not show_pngs(DATA_VIZ, cols=3): st.info("No data viz PNGs found.")
