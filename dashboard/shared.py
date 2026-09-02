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

# ── Shared CSS ────────────────────────────────────────────────────────────────
GLOBAL_CSS = """
<style>
/* Metric cards */
div[data-testid="metric-container"] {
    background:rgba(30, 41, 59, 0.7); border:1px solid rgba(255, 255, 255, 0.08);
    border-radius:12px; padding:16px 20px;
    box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.1), 0 2px 4px -1px rgba(0, 0, 0, 0.06);
    backdrop-filter: blur(10px);
    transition: transform 0.2s ease, box-shadow 0.2s ease;
}
div[data-testid="metric-container"]:hover {
    transform: translateY(-2px);
    box-shadow: 0 10px 15px -3px rgba(0, 0, 0, 0.2), 0 4px 6px -2px rgba(0, 0, 0, 0.1);
    border-color: rgba(34, 197, 94, 0.4);
}
div[data-testid="metric-container"] label {
    font-size:13px !important; color:#94a3b8 !important;
    font-weight:600 !important; text-transform:uppercase; letter-spacing:.05em;
}
div[data-testid="metric-container"] div[data-testid="stMetricValue"] {
    font-size:32px !important; font-weight:800 !important; color:#f8fafc !important;
}
div[data-testid="stMetricDelta"] { font-size:14px !important; font-weight:600; }

/* Coloured callout boxes */
.plain-box {
    background:rgba(34, 197, 94, 0.1); border-left:4px solid #22c55e;
    padding:16px 20px; border-radius:8px; margin:12px 0 20px;
    font-size:15px; color:#e2e8f0; line-height:1.6;
}
.warn-box {
    background:rgba(245, 158, 11, 0.1); border-left:4px solid #f59e0b;
    padding:16px 20px; border-radius:8px; margin:12px 0 20px;
    font-size:15px; color:#e2e8f0; line-height:1.6;
}
.info-box {
    background:rgba(59, 130, 246, 0.1); border-left:4px solid #3b82f6;
    padding:16px 20px; border-radius:8px; margin:12px 0 20px;
    font-size:15px; color:#e2e8f0; line-height:1.6;
}
.policy-card {
    background:rgba(30, 41, 59, 0.5); border:1px solid rgba(255,255,255,0.08);
    border-radius:10px; padding:16px; margin-bottom:12px;
    transition: all 0.2s ease;
}
.policy-card:hover {
    background:rgba(30, 41, 59, 0.8);
    border-color: rgba(255,255,255,0.2);
}
/* Page header accent */
h1 { border-bottom:1px solid rgba(255,255,255,0.1); padding-bottom:12px; margin-bottom:24px; font-weight: 800; letter-spacing: -0.02em; }
h2, h3 { font-weight: 700; color: #f1f5f9; letter-spacing: -0.01em; }
hr { border-color: rgba(255,255,255,0.1); }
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
        title=dict(text=title, font=dict(size=16, color="#f8fafc"), x=0),
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#94a3b8", size=12),
        height=height,
        margin=dict(l=50, r=20, t=50, b=50),
        xaxis=dict(title=xlabel, gridcolor="rgba(255,255,255,0.05)", zerolinecolor="rgba(255,255,255,0.1)"),
        yaxis=dict(title=ylabel, gridcolor="rgba(255,255,255,0.05)", zerolinecolor="rgba(255,255,255,0.1)"),
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(size=11, color="#cbd5e1")),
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
        grid[i % cols].image(png, caption=f"{caption_prefix}{name}",
                             use_container_width=True)
    return True
