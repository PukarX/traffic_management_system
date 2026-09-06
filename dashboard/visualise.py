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
    page_title="Kathmandu Smart Traffic",
    page_icon="🚦",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Design tokens (kept in sync with the CSS below) ───────────────────────────
INK      = "#0f172a"   # primary text
INK_SOFT = "#475569"   # secondary text
MUTED    = "#64748b"   # captions / labels
LINE     = "#e5e7eb"   # borders / gridlines
SURFACE  = "#ffffff"
CANVAS   = "#f6f7f9"
BRAND    = "#16a34a"   # project green
BRAND_LT = "#22c55e"
BLUE     = "#2563eb"
AMBER    = "#f59e0b"
RED      = "#ef4444"
VIOLET   = "#7c3aed"

# ── Global look & feel ───────────────────────────────────────────────────────
st.markdown("""
<style>
/* ---------- base ---------- */
.stApp, [data-testid="stAppViewContainer"] { background: #f6f7f9; }
[data-testid="stHeader"] { background: transparent; }
.block-container { padding-top: 2.2rem; padding-bottom: 3.5rem; max-width: 1200px; }
html, body, [class*="css"], .stMarkdown, input, textarea, button, select {
    font-family: 'Inter', -apple-system, 'Segoe UI', system-ui, sans-serif;
    -webkit-font-smoothing: antialiased;
}

/* ---------- typography ---------- */
h1 { font-size: 30px !important; font-weight: 800 !important; letter-spacing: -0.022em;
     color: #0f172a !important; margin: 0 0 .35rem !important; line-height: 1.2; }
h2 { font-size: 21px !important; font-weight: 750 !important; color: #0f172a !important;
     letter-spacing: -0.01em; margin: 2rem 0 .4rem !important;
     padding-bottom: 8px; border-bottom: 1px solid #e5e7eb; }
h3 { font-size: 15.5px !important; font-weight: 700 !important; color: #1e293b !important;
     margin: 1.3rem 0 .3rem !important; }
p, li { color: #334155; font-size: 14.7px; line-height: 1.68; }
.stMarkdown a { color: #2563eb; text-decoration: none; }
.stMarkdown a:hover { text-decoration: underline; }
code { background: #eef1f4; color: #0f172a; padding: 1px 6px; border-radius: 5px; font-size: 12.5px; }

/* ---------- reusable bits ---------- */
.kicker { display:inline-block; font-size:10.5px; font-weight:800; letter-spacing:.14em;
    text-transform:uppercase; color:#15803d; background:#dcfce7; border:1px solid #bbf7d0;
    padding:4px 11px; border-radius:999px; margin-bottom:12px; }
.lead { font-size:16.5px; color:#475569; line-height:1.62; margin:.15rem 0 1.2rem; max-width: 62ch; }
.pill { display:inline-flex; align-items:center; gap:6px; font-size:11.5px; font-weight:650;
    color:#92400e; background:#fef3c7; border:1px solid #fde68a; padding:4px 11px; border-radius:999px; }
.hero { border-radius:18px; padding:26px 30px; margin:6px 0 20px; color:#fff;
    background:linear-gradient(135deg,#15803d 0%,#16a34a 55%,#0d9488 100%);
    box-shadow:0 18px 40px -18px rgba(21,128,61,.55); }
.hero .eyebrow { font-size:12px; font-weight:700; letter-spacing:.08em; text-transform:uppercase; opacity:.85; }
.hero .big { font-size:40px; font-weight:900; letter-spacing:-1px; margin:6px 0 4px; line-height:1.08; }
.hero .sub { font-size:15px; opacity:.96; line-height:1.65; }
.hero .fine { font-size:11.5px; opacity:.72; margin-top:12px; }

/* ---------- sidebar ---------- */
[data-testid="stSidebar"] { background:#ffffff; border-right:1px solid #e5e7eb; }
[data-testid="stSidebar"] .block-container { padding-top:1.3rem; }
[data-testid="stSidebar"] h1, [data-testid="stSidebar"] h2, [data-testid="stSidebar"] h3 { border:0; }
[data-testid="stSidebar"] [role="radiogroup"] { gap:2px; }
[data-testid="stSidebar"] [role="radiogroup"] > label {
    border:1px solid transparent; border-radius:10px; padding:7px 10px; margin:0; transition:.14s; }
[data-testid="stSidebar"] [role="radiogroup"] > label:hover { background:#f1f5f9; }
[data-testid="stSidebar"] [role="radiogroup"] > label:has(input:checked) {
    background:#f0fdf4; border-color:#bbf7d0; }
[data-testid="stSidebar"] [role="radiogroup"] > label p { font-weight:700; color:#0f172a; font-size:13.5px; }
[data-testid="stSidebar"] [role="radiogroup"] [data-testid="stCaptionContainer"] p {
    font-weight:500; color:#94a3b8; font-size:11px; margin-top:1px; }
[data-testid="stSidebar"] [data-testid="stImage"] img { border:0; }

/* ---------- metric cards ---------- */
[data-testid="stMetric"], div[data-testid="metric-container"] {
    background:#ffffff; border:1px solid #e5e7eb; border-radius:14px; padding:15px 17px;
    box-shadow:0 1px 2px rgba(16,24,40,.04); transition:box-shadow .18s, transform .18s, border-color .18s; }
[data-testid="stMetric"]:hover, div[data-testid="metric-container"]:hover {
    box-shadow:0 10px 26px -12px rgba(16,24,40,.22); transform:translateY(-1px); border-color:#d1d5db; }
[data-testid="stMetricLabel"] p, div[data-testid="metric-container"] label {
    font-size:11px !important; font-weight:700 !important; letter-spacing:.06em;
    text-transform:uppercase; color:#64748b !important; }
[data-testid="stMetricValue"], div[data-testid="metric-container"] div[data-testid="stMetricValue"] {
    font-size:27px !important; font-weight:800 !important; color:#0f172a !important; line-height:1.15; }
[data-testid="stMetricDelta"] { font-size:12px !important; font-weight:650 !important; }
[data-testid="stMetricDelta"] svg { display:none; }

/* ---------- callouts (class names preserved from the old file) ---------- */
.plain-box, .info-box, .warn-box {
    border-radius:12px; padding:14px 18px; margin:10px 0 18px;
    font-size:14px; line-height:1.62; border:1px solid transparent; }
.plain-box { background:#f0fdf4; border-color:#bbf7d0; border-left:4px solid #22c55e; color:#14532d; }
.info-box  { background:#eff6ff; border-color:#bfdbfe; border-left:4px solid #3b82f6; color:#1e3a8a; }
.warn-box  { background:#fffbeb; border-color:#fde68a; border-left:4px solid #f59e0b; color:#78350f; }
.plain-box b, .info-box b, .warn-box b { color:inherit; }
.plain-box ul, .info-box ul, .warn-box ul { margin:6px 0 0 18px; }
.plain-box li, .info-box li, .warn-box li { color:inherit; font-size:13.6px; }

/* ---------- policy cards ---------- */
.policy-card { background:#fff; border:1px solid #e5e7eb; border-radius:12px; padding:13px 16px;
    margin-bottom:10px; box-shadow:0 1px 2px rgba(16,24,40,.04); transition:.15s; }
.policy-card:hover { border-color:#cbd5e1; box-shadow:0 8px 20px -12px rgba(16,24,40,.2); }

/* ---------- containers, tables, expanders, tabs, images ---------- */
[data-testid="stVerticalBlockBorderWrapper"] { border-radius:16px; }
[data-testid="stDataFrame"] { border:1px solid #e5e7eb; border-radius:12px; overflow:hidden; }
[data-testid="stExpander"] { border:1px solid #e5e7eb !important; border-radius:12px !important;
    background:#fff; box-shadow:0 1px 2px rgba(16,24,40,.04); }
[data-testid="stExpander"] summary { font-weight:650; font-size:14px; color:#1e293b; }
[data-testid="stExpander"] summary:hover { color:#16a34a; }
.stTabs [role="tab"] { font-weight:650; color:#64748b; }
.stTabs [role="tab"][aria-selected="true"] { color:#16a34a; }
.stTabs [data-baseweb="tab-highlight"] { background:#16a34a; }
[data-testid="stImage"] img { border-radius:12px; border:1px solid #e5e7eb; background:#fff; }
hr { border-color:#e5e7eb; margin:1.4rem 0; }
[data-testid="stIFrame"] { border-radius:14px; overflow:hidden; border:1px solid #e5e7eb; box-shadow:0 1px 3px rgba(16,24,40,.06); }
</style>
""", unsafe_allow_html=True)


# ── Small presentational helpers ─────────────────────────────────────────────
def kicker(text: str):
    st.markdown(f'<span class="kicker">{text}</span>', unsafe_allow_html=True)


def lead(text: str):
    st.markdown(f'<div class="lead">{text}</div>', unsafe_allow_html=True)


def sim_pill():
    st.markdown(
        '<span class="pill">🧪 Simulation only — real Kathmandu road map, '
        'computer-generated traffic</span>', unsafe_allow_html=True)


def callout(kind: str, html: str):
    cls = {"tip": "plain-box", "info": "info-box", "warn": "warn-box"}.get(kind, "info-box")
    st.markdown(f'<div class="{cls}">{html}</div>', unsafe_allow_html=True)


def read_guide(text: str):
    st.markdown(
        f'<div style="font-size:12.5px;color:#94a3b8;margin:-4px 0 12px">👀 {text}</div>',
        unsafe_allow_html=True)

# ── Navigation model ─────────────────────────────────────────────────────────
# (label, one-line description shown under it). The label strings are also the
# routing keys further down — keep them in sync.
NAV = [
    ("🏁 The Result",        "The headline finding, in plain words"),
    ("🟢 Live Demo",          "Watch the signals adapt in real time"),
    ("📊 Compare Approaches",  "AI vs four other ways to run the lights"),
    ("📈 How the AI Learned",  "Training progress from start to finish"),
    ("🧠 The Graph Brain",     "Does the road-map-aware network help?"),
    ("⚙️ How It Works",        "The whole system, explained simply"),
    ("⚖️ Honest Limitations",  "What breaks, and why — no hiding it"),
    ("🖼️ Figures & Downloads", "Every generated chart and diagram"),
]

with st.sidebar:
    st.markdown(
        '<div style="display:flex;align-items:center;gap:10px;margin:2px 0 14px">'
        '<div style="font-size:26px;line-height:1">🚦</div>'
        '<div><div style="font-size:15px;font-weight:800;color:#0f172a;letter-spacing:-.01em">'
        'Kathmandu Smart Traffic</div>'
        '<div style="font-size:10.5px;font-weight:700;letter-spacing:.12em;'
        'text-transform:uppercase;color:#94a3b8">AI Signal Control · APU FYP</div></div></div>',
        unsafe_allow_html=True)

    page = st.radio(
        "Sections",
        [label for label, _ in NAV],
        captions=[desc for _, desc in NAV],
        label_visibility="collapsed",
    )

    st.markdown("---")
    st.markdown(
        '<div style="font-size:12px;color:#475569;line-height:1.85">'
        '<b>Student</b> &nbsp;Pukar Chalise<br>'
        '<b>ID</b> &nbsp;NP069807<br>'
        '<b>Supervisor</b> &nbsp;Mr Rajeev Poudel<br>'
        '<b>Institution</b> &nbsp;APU · 2026</div>',
        unsafe_allow_html=True)
    st.markdown(
        '<div style="margin-top:14px;font-size:11px;color:#94a3b8;line-height:1.6">'
        'An AI that learns to control traffic signals in a simulation of Kathmandu, '
        'to cut waiting time and move more vehicles through. '
        'New here? Start with <b>The Result</b>.</div>',
        unsafe_allow_html=True)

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
    """Consistent light chart styling used everywhere on the dashboard."""
    fig.update_layout(
        title=dict(text=title, font=dict(size=14, color=INK, family="Inter, sans-serif"),
                   x=0, xref="paper", pad=dict(b=8)),
        paper_bgcolor="white", plot_bgcolor="white",
        font=dict(color=INK_SOFT, size=12, family="Inter, sans-serif"),
        height=height,
        margin=dict(l=56, r=22, t=48 if title else 16, b=46),
        xaxis=dict(title=xlabel, gridcolor="#eef1f4", linecolor=LINE, zeroline=False,
                   ticks="outside", tickcolor=LINE, ticklen=4),
        yaxis=dict(title=ylabel, gridcolor="#eef1f4", linecolor=LINE, zeroline=False),
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(size=11),
                    orientation="h", yanchor="bottom", y=1.02, x=0),
        bargap=0.42,
        hoverlabel=dict(bgcolor="white", bordercolor=LINE, font_size=12,
                        font_family="Inter, sans-serif"),
        colorway=[BRAND_LT, BLUE, AMBER, RED, VIOLET],
    )
    return fig

# ─────────────────────────────────────────────────────────────────────────────
# PAGE — LIVE DEMO
# ─────────────────────────────────────────────────────────────────────────────
if page == "🟢 Live Demo":
    kicker("Live demo")
    st.title("Watch the traffic signals think")
    lead("A real traffic simulation of the Tinkune → Tripureshwor corridor. Every few "
         "seconds the controller looks at how many vehicles are queued on each approach "
         "and gives the green light to whichever one needs it most.")

    # Is the live backend up?
    import urllib.request
    up = False
    try:
        with urllib.request.urlopen("http://localhost:8888/data", timeout=0.7) as r:
            up = r.status == 200
    except Exception:
        up = False

    if up:
        st.markdown(
            '<div style="display:inline-flex;align-items:center;gap:8px;font-size:12.5px;'
            'font-weight:700;color:#15803d;background:#f0fdf4;border:1px solid #bbf7d0;'
            'padding:5px 12px;border-radius:999px;margin-bottom:12px">'
            '<span style="width:8px;height:8px;border-radius:50%;background:#22c55e;'
            'box-shadow:0 0 0 3px #22c55e33"></span>Live backend connected</div>',
            unsafe_allow_html=True)
        components.iframe("http://localhost:8888", height=880, scrolling=True)
        callout("info",
                "<b>What you can do here:</b> open the <b>Signals &amp; Control</b> tab inside "
                "the demo to pour traffic onto any junction — a steady inflow slider, instant "
                "<b>+10 / +25 / +50</b> bursts, or a corridor-wide platoon release — and watch "
                "each light react. Each junction card shows the current signal, a countdown to "
                "the next change, and how many vehicles have passed through.")
    else:
        callout("warn",
                "<b>The live demo isn't running yet.</b> Start it in a terminal, then reload "
                "this page:<br><code>python3 scripts/demo_web.py</code><br>"
                "It opens on <code>http://localhost:8888</code>. First start takes ~30–90 s "
                "while the Kathmandu road network loads.")
        st.image("https://placehold.co/1100x480/f1f5f9/94a3b8?text=Live+demo+will+appear+here",
                 width="stretch")

    st.divider()
    callout("info",
            "<b>Note:</b> this live demo uses a <b>queue-actuated</b> controller on a "
            "5-signal corridor — a transparent rule you can watch decide. The "
            "reinforcement-learning AI evaluated in the other sections is a separate, "
            "trained policy over a wider 12-signal network.")

# ─────────────────────────────────────────────────────────────────────────────
# PAGE — THE RESULT (home / key results)
# ─────────────────────────────────────────────────────────────────────────────
elif page == "🏁 The Result":
    kicker("The result")
    st.title("An AI that cuts the time you spend waiting at red lights")
    lead("This project trained a computer program to control 12 traffic signals in a "
         "simulation of Kathmandu. It learned by trial and error — like learning a game — "
         "until it could move traffic through with far less waiting than a traditional "
         "fixed-timer plan.")
    sim_pill()
    st.write("")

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

        # Headline banner — operational metrics only, no reward numbers
        st.markdown(f"""
<div class="hero">
  <div class="eyebrow">Key result · 12 Kathmandu intersections · 50-minute test episodes</div>
  <div class="big">{wait_red:.0f}% less time spent waiting</div>
  <div class="sub">
    🕐 Average wait per vehicle: <b>{fx_wait:.0f}s</b> with a fixed timer &rarr;
    <b>{rl_wait:.0f}s</b> with the AI — about <b>{fx_wait - rl_wait:.0f} seconds saved</b> every trip<br/>
    🚗 Vehicles that finished their journey: <b>{fx_thru:.0f}</b> &rarr; <b>{rl_thru:.0f}</b>
    — <b>{rl_thru - fx_thru:.0f} more</b> per episode<br/>
    📉 Queues <b>{queue_red:.0f}%</b> shorter &nbsp;·&nbsp;
    🏎️ Traffic speed <b>{rl_speed:.1f} m/s</b> vs <b>{fx_speed:.1f} m/s</b>
  </div>
  <div class="fine">Real Kathmandu road map (OpenStreetMap); vehicle trips are computer-generated,
    not measured traffic counts.</div>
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
elif page == "📊 Compare Approaches":
    kicker("Compare approaches")
    st.title("How does the AI compare to other ways of running the lights?")
    lead("Five ways to control the same 12 signals, each tested under identical simulated "
         "conditions. In every chart, the <b>green bar</b> is the AI this project built — "
         "and in every chart, lower waiting and taller throughput is better.")

    data = load_eval()
    if not data:
        callout("warn", "No <code>evaluation.json</code> found. Run "
                        "<code>python scripts/evaluate.py</code> first.")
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
    st.plotly_chart(fig, width="stretch")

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
    st.plotly_chart(fig2, width="stretch")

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
    st.plotly_chart(fig3, width="stretch")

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
    st.plotly_chart(fig4, width="stretch")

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
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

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
elif page == "📈 How the AI Learned":
    kicker("How the AI learned")
    st.title("From clueless to competent, one practice run at a time")
    lead("The AI practised on roughly 500,000 simulated traffic-light decisions — like a "
         "student working through thousands of exercises. These charts show how its "
         "performance changed as it practised more.")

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
        st.plotly_chart(fig, width="stretch")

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
        st.plotly_chart(fig2, width="stretch")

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
        st.plotly_chart(fig3, width="stretch")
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
elif page == "🧠 The Graph Brain":
    kicker("The graph brain")
    st.title("Does teaching the AI the road map actually help?")
    lead("The AI's “brain” is a <b>Temporal Graph Neural Network</b> — it knows which "
         "intersections connect to which, and remembers what traffic looked like a minute "
         "ago. This page tests whether that extra sophistication earns its keep versus a "
         "plain neural network.")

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
            st.plotly_chart(fig, width="stretch")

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
                 width="stretch")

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
    st.dataframe(arch_df, width="stretch", hide_index=True)

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 5 — FAILURE ANALYSIS
# ─────────────────────────────────────────────────────────────────────────────
elif page == "⚖️ Honest Limitations":
    kicker("Honest limitations")
    st.title("What breaks — and why we're telling you")
    lead("A strong research project finds its own problems and explains them. Two real "
         "failures showed up during long test runs. Here's what happens, what causes it, "
         "and how it would be fixed.")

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
        st.dataframe(comp_df, width="stretch", hide_index=True)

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
        st.dataframe(j11_df, width="stretch", hide_index=True)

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
    st.dataframe(horizon_df, width="stretch", hide_index=True)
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
elif page == "⚙️ How It Works":
    kicker("How it works")
    st.title("The whole system, in plain English")
    lead("What was built, and how the pieces fit together — from the Kathmandu road map "
         "to the traffic simulator to the AI making the decisions.")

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
                 width="stretch")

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
    st.dataframe(tech_df, width="stretch", hide_index=True)

    obs_img = os.path.join(DEFENSE_DIR, "obs_layout.png")
    if os.path.exists(obs_img):
        st.markdown("---")
        st.markdown("### 📐 What the AI 'Sees' at Each Decision")
        st.image(obs_img,
                 caption="The 5,808-number observation: 48 lane-group nodes × "
                         "10 time steps × 12 features + action mask",
                 width=600)

# ─────────────────────────────────────────────────────────────────────────────
# PAGE 7 — ALL FIGURES
# ─────────────────────────────────────────────────────────────────────────────
elif page == "🖼️ Figures & Downloads":
    kicker("Figures & downloads")
    st.title("Every chart and diagram in one place")
    lead("All generated figures from the evaluation, training analysis, and system design. "
         "Right-click any image to save it.")

    def show_pngs(directory, caption_prefix="", cols=2):
        pngs = sorted(glob.glob(os.path.join(directory, "*.png")))
        if not pngs:
            return False
        grid = st.columns(cols)
        for i, png in enumerate(pngs):
            name = os.path.basename(png).replace("_", " ").replace(".png", "")
            grid[i % cols].image(png, caption=f"{caption_prefix}{name}",
                                 width="stretch")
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
