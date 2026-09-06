"""
shared.py — data loaders, constants, and CSS shared across all pages.
Import this in every page file.
"""
from __future__ import annotations
import glob, json, os
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# ── Paths ─────────────────────────────────────────────────────────────────────
_HERE       = os.path.dirname(os.path.abspath(__file__))
RESULTS_DIR = os.path.join(_HERE, "../results")
DEFENSE_DIR = os.path.join(RESULTS_DIR, "defense")
PLOTS_DIR   = os.path.join(RESULTS_DIR, "evaluation_plots")
DATA_VIZ    = os.path.join(RESULTS_DIR, "data_viz")
DIAGRAMS_DIR= os.path.join(RESULTS_DIR, "diagrams")

# ── Policy metadata ───────────────────────────────────────────────────────────
POLICIES = ["fixed_time", "random", "max_pressure", "rl_det", "rl_stoch"]
POLICY_LABELS = {
    "fixed_time":   "Fixed Timer",
    "random":       "Random",
    "max_pressure": "Queue Pressure",
    "rl_det":       "AI (strict) ⚠",
    "rl_stoch":     "AI (smart) ★",
}
POLICY_DESC = {
    "fixed_time":   "Traditional: signals change on a fixed clock, regardless of traffic.",
    "random":       "Baseline: signals change randomly — no intelligence at all.",
    "max_pressure": "Heuristic: always serves the lane with the most waiting vehicles.",
    "rl_det":       "AI (deterministic/greedy mode). Known failure: freezes on one phase.",
    "rl_stoch":     "AI (smart/stochastic mode). Best overall performance.",
}
POLICY_COLORS = {
    "fixed_time":   "#6b7280",
    "random":       "#3b82f6",
    "max_pressure": "#f59e0b",
    "rl_det":       "#ef4444",
    "rl_stoch":     "#22c55e",
}

# ── Shared CSS (light design system — matches dashboard/visualise.py) ──────────
GLOBAL_CSS = """
<style>
.stApp, [data-testid="stAppViewContainer"] { background:#f6f7f9; }
[data-testid="stHeader"] { background:transparent; }
.block-container { max-width:1200px; padding-top:2rem; }
html, body, [class*="css"], .stMarkdown { font-family:'Inter',-apple-system,'Segoe UI',system-ui,sans-serif; }

/* Metric cards */
[data-testid="stMetric"], div[data-testid="metric-container"] {
    background:#ffffff; border:1px solid #e5e7eb; border-radius:14px; padding:15px 17px;
    box-shadow:0 1px 2px rgba(16,24,40,.04);
    transition:transform .18s ease, box-shadow .18s ease, border-color .18s ease;
}
[data-testid="stMetric"]:hover, div[data-testid="metric-container"]:hover {
    transform:translateY(-1px);
    box-shadow:0 10px 26px -12px rgba(16,24,40,.22); border-color:#d1d5db;
}
[data-testid="stMetricLabel"] p, div[data-testid="metric-container"] label {
    font-size:11px !important; color:#64748b !important;
    font-weight:700 !important; text-transform:uppercase; letter-spacing:.06em;
}
[data-testid="stMetricValue"], div[data-testid="metric-container"] div[data-testid="stMetricValue"] {
    font-size:27px !important; font-weight:800 !important; color:#0f172a !important;
}
[data-testid="stMetricDelta"] { font-size:12px !important; font-weight:650; }
[data-testid="stMetricDelta"] svg { display:none; }

/* Coloured callout boxes */
.plain-box, .info-box, .warn-box {
    border-radius:12px; padding:14px 18px; margin:10px 0 18px;
    font-size:14px; line-height:1.62; border:1px solid transparent;
}
.plain-box { background:#f0fdf4; border-color:#bbf7d0; border-left:4px solid #22c55e; color:#14532d; }
.info-box  { background:#eff6ff; border-color:#bfdbfe; border-left:4px solid #3b82f6; color:#1e3a8a; }
.warn-box  { background:#fffbeb; border-color:#fde68a; border-left:4px solid #f59e0b; color:#78350f; }
.plain-box b, .info-box b, .warn-box b { color:inherit; }

.policy-card {
    background:#fff; border:1px solid #e5e7eb; border-radius:12px; padding:13px 16px;
    margin-bottom:10px; box-shadow:0 1px 2px rgba(16,24,40,.04); transition:.15s ease;
}
.policy-card:hover { border-color:#cbd5e1; box-shadow:0 8px 20px -12px rgba(16,24,40,.2); }

h1 { border-bottom:1px solid #e5e7eb; padding-bottom:12px; margin-bottom:22px;
     font-weight:800; letter-spacing:-.02em; color:#0f172a; }
h2, h3 { font-weight:700; color:#0f172a; letter-spacing:-.01em; }
hr { border-color:#e5e7eb; }
[data-testid="stSidebar"] { background:#ffffff; border-right:1px solid #e5e7eb; }
[data-testid="stDataFrame"] { border:1px solid #e5e7eb; border-radius:12px; overflow:hidden; }
[data-testid="stExpander"] { border:1px solid #e5e7eb !important; border-radius:12px !important; background:#fff; }
[data-testid="stImage"] img { border-radius:12px; border:1px solid #e5e7eb; }
</style>
"""

def inject_css():
    st.markdown(GLOBAL_CSS, unsafe_allow_html=True)

# ── Data loaders (cached) ─────────────────────────────────────────────────────
@st.cache_data(ttl=60)
def load_eval() -> dict | None:
    p = os.path.join(RESULTS_DIR, "evaluation.json")
    return json.load(open(p)) if os.path.exists(p) else None

@st.cache_data(ttl=60)
def load_curve() -> list | None:
    p = os.path.join(RESULTS_DIR, "learning_curve.json")
    return json.load(open(p)) if os.path.exists(p) else None

@st.cache_data(ttl=60)
def load_graph() -> dict | None:
    p = os.path.join(RESULTS_DIR, "road_graph.json")
    return json.load(open(p)) if os.path.exists(p) else None

@st.cache_data(ttl=60)
def load_monitors(pattern: str) -> pd.DataFrame | None:
    files = sorted(glob.glob(pattern, recursive=True))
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

# ── Chart helper ──────────────────────────────────────────────────────────────
def chart_layout(fig: go.Figure, title="", height=340,
                 xlabel="", ylabel="") -> go.Figure:
    fig.update_layout(
        title=dict(text=title, font=dict(size=14, color="#0f172a",
                                         family="Inter, sans-serif"), x=0, xref="paper"),
        paper_bgcolor="white", plot_bgcolor="white",
        font=dict(color="#475569", size=12, family="Inter, sans-serif"),
        height=height,
        margin=dict(l=56, r=22, t=48 if title else 16, b=46),
        xaxis=dict(title=xlabel, gridcolor="#eef1f4", linecolor="#e5e7eb", zeroline=False,
                   ticks="outside", tickcolor="#e5e7eb", ticklen=4),
        yaxis=dict(title=ylabel, gridcolor="#eef1f4", linecolor="#e5e7eb", zeroline=False),
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(size=11),
                    orientation="h", yanchor="bottom", y=1.02, x=0),
        bargap=0.42,
        hoverlabel=dict(bgcolor="white", bordercolor="#e5e7eb", font_size=12),
        colorway=["#22c55e", "#2563eb", "#f59e0b", "#ef4444", "#7c3aed"],
    )
    return fig

def show_pngs(directory: str, cols: int = 2, caption_prefix: str = "") -> bool:
    import glob as _glob
    pngs = sorted(_glob.glob(os.path.join(directory, "*.png")))
    if not pngs:
        return False
    grid = st.columns(cols)
    for i, png in enumerate(pngs):
        name = os.path.basename(png).replace("_", " ").replace(".png", "").title()
        grid[i % cols].image(png, caption=f"{caption_prefix}{name}", width="stretch")
    return True
