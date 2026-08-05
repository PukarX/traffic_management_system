"""
Streamlit dashboard for the Kathmandu smart-traffic evaluation: training
progress, the 5-policy multi-seed comparison (with permutation p-values),
the learning curve, and the report figures.

Run with: streamlit run dashboard/visualise.py
"""

import os
import json
import glob
import re

import streamlit as st
import pandas as pd
import plotly.graph_objects as go

RESULTS_DIR = os.path.join(os.path.dirname(__file__), "../results")
PLOTS_DIR = os.path.join(RESULTS_DIR, "evaluation_plots")

POLICIES = ["fixed_time", "random", "max_pressure", "rl_det", "rl_stoch"]
POLICY_COLORS = {"fixed_time": "#8a8a8a", "random": "#c9c9c9",
                 "max_pressure": "#2a7ab0", "rl_det": "#d62728",
                 "rl_stoch": "#2ca02c"}

st.set_page_config(page_title="Kathmandu Smart Traffic Dashboard", layout="wide")
st.title("Smart Traffic Signal Control — Kathmandu")
st.markdown("**FYP: TGN + Reinforcement Learning | APU | Pukar Chalishe NP069807**")


def load_eval():
    path = os.path.join(RESULTS_DIR, "evaluation.json")
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def load_report_pvals():
    path = os.path.join(RESULTS_DIR, "evaluation_report.md")
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        text = f.read()
    rows = re.findall(r"\|\s*(total_reward|avg_wait_time_s|avg_queue_length"
                      r"|total_throughput)\s*\|\s*([0-9.]+)\s*\|",
                      text)
    return {m: float(p) for m, p in rows}


def perm_test_pvalue(a, b):
    """Exact two-sided paired sign-flip permutation test (np only)."""
    import numpy as np
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) != len(b) or len(a) == 0:
        return float("nan")
    d = a - b
    obs = abs(d.mean())
    if obs == 0:
        return 1.0
    count = total = 0
    for bits in range(1 << len(d)):
        signs = np.array([1.0 if (bits >> i) & 1 == 0 else -1.0
                          for i in range(len(d))])
        total += 1
        if abs((d * signs).mean()) >= obs - 1e-12:
            count += 1
    return count / total


# ---------------------------------------------------------------------------
st.header("1. Training Progress")
monitor_files = sorted(glob.glob(os.path.join(RESULTS_DIR, "*.monitor.csv")))
if monitor_files:
    dfs = []
    for f in monitor_files:
        try:
            dfs.append(pd.read_csv(f, skiprows=1))
        except Exception:
            pass
    if dfs:
        df = pd.concat(dfs).sort_values("t").reset_index(drop=True)
        df["episode"] = range(len(df))
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=df["episode"], y=df["r"].rolling(20).mean(),
                                 name="Reward (20-ep avg)",
                                 line=dict(color="#00aaff")))
        fig.update_layout(title="Episode Reward During Training",
                          xaxis_title="Episode", yaxis_title="Reward")
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("No readable monitor.csv files.")
else:
    st.info("No training data yet. Run `python scripts/train.py` first.")


# ---------------------------------------------------------------------------
st.header("2. Policy Evaluation (5 seeds x 600 steps)")
data = load_eval()
if not data:
    st.warning("No evaluation.json yet. Run `python scripts/evaluate.py`.")
else:
    seeds = data.pop("_seeds", None) or {}
    pvals = load_report_pvals()
    present = [p for p in POLICIES if p in data]

    rows = []
    for p in present:
        rows.append({
            "policy": p,
            "total_reward": f"{data[p]['total_reward']['mean']:.0f} ± "
                            f"{data[p]['total_reward']['std']:.0f}",
            "avg_wait_time_s": f"{data[p]['avg_wait_time_s']['mean']:.1f} ± "
                               f"{data[p]['avg_wait_time_s']['std']:.1f}",
            "avg_queue_length": f"{data[p]['avg_queue_length']['mean']:.3f}",
            "total_throughput": f"{data[p]['total_throughput']['mean']:.0f}",
            "avg_speed_mps": f"{data[p]['avg_speed_mps']['mean']:.2f}",
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True)

    # recompute p-values from persisted per-seed vectors when available
    if seeds and "rl_stoch" in seeds and "fixed_time" in seeds:
        st.markdown("**Permutation test (rl_stoch vs fixed_time, "
                    "exact paired sign-flip):**")
        for m in ["total_reward", "avg_wait_time_s", "avg_queue_length",
                  "total_throughput"]:
            a = [r[m] for r in seeds["rl_stoch"]]
            b = [r[m] for r in seeds["fixed_time"]]
            p = perm_test_pvalue(a, b)
            verdict = "significant (p<0.05)" if p < 0.05 else "not significant"
            st.markdown(f"- `{m}`: p = **{p:.3f}** → {verdict}")
        st.caption("Note: with 5 seeds the exact test's resolution floor is "
                   "1/32 ≈ 0.031, so p can only be < 0.05 if every seed agrees "
                   "and the effect is large.")
    else:
        st.markdown("**Permutation p-values** (from the report):")
        for m in ["total_reward", "avg_wait_time_s", "avg_queue_length",
                  "total_throughput"]:
            p = pvals.get(m, float("nan"))
            st.markdown(f"- `{m}`: p = **{p:.3f}**")
        st.caption("Re-run `python scripts/evaluate.py --seeds 5` to persist "
                   "per-seed vectors and recompute p-values live.")

    # bar charts
    for m, title in [("total_reward", "Total reward (higher better)"),
                     ("avg_wait_time_s", "Avg wait per lane-step, s (lower better)"),
                     ("avg_queue_length", "Avg queue length (lower better)"),
                     ("total_throughput", "Vehicles arrived (higher better)")]:
        fig = go.Figure(go.Bar(
            x=present,
            y=[data[p][m]["mean"] for p in present],
            error_y=dict(type="data",
                         array=[data[p][m]["std"] for p in present]),
            marker_color=[POLICY_COLORS[p] for p in present],
        ))
        fig.update_layout(title=title, xaxis_title="Policy", yaxis_title=title)
        st.plotly_chart(fig, use_container_width=True)

    st.markdown("**Honest summary (see `results/evaluation_report.md`):** "
                "rl_stoch beats the *untuned* fixed-time reference on wait/"
                "throughput but the test is underpowered at n=5 (p≈0.062); "
                "`random` also beats fixed_time, and rl_stoch ≈ random. "
                "`rl_det` collapses because greedy argmax freezes each signal "
                "on one phase (incl. yellow/all-red) — the obs has no phase "
                "memory. `max_pressure` is degenerate because demand is too "
                "sparse for the queue signal.")


# ---------------------------------------------------------------------------
st.header("3. Learning Curve (checkpoints)")
curve_path = os.path.join(RESULTS_DIR, "learning_curve.json")
if os.path.exists(curve_path):
    with open(curve_path) as f:
        rows = json.load(f)
    xs = [r["timesteps"] if r["timesteps"] is not None else 600000
          for r in rows]
    labels = [r["checkpoint"].replace(".zip", "") for r in rows]
    fig = go.Figure(go.Scatter(
        x=xs, y=[r["mean_reward"] for r in rows], mode="lines+markers",
        error_y=dict(type="data",
                     array=[r["std_reward"] for r in rows]),
        line=dict(color="#00aaff")))
    fig.update_layout(title="Reward at training checkpoints (stochastic rollout)",
                      xaxis_title="timesteps",
                      yaxis_title="mean reward",
                      xaxis=dict(tickmode="array", tickvals=xs, ticktext=labels))
    st.plotly_chart(fig, use_container_width=True)
    st.caption("Caveat: the <500K checkpoint series is from the earlier "
               "July-18 run; `parallel_final` is the newer run. Trend is flat — "
               "training did not visibly improve the reward.")
else:
    st.info("No learning_curve.json yet. Run `python scripts/eval_curve.py`.")


# ---------------------------------------------------------------------------
st.header("4. Report Figures")
pngs = sorted(glob.glob(os.path.join(PLOTS_DIR, "*.png")))
if pngs:
    for png in pngs:
        st.image(png, caption=os.path.basename(png), use_container_width=True)
else:
    st.info("No plots yet.")


# ---------------------------------------------------------------------------
st.header("5. Kathmandu Network Summary")
col1, col2, col3 = st.columns(3)
col1.metric("Intersections (Nodes)", "46,286")
col2.metric("Roads (Edges)", "112,194")
col3.metric("Traffic Lights", "179")

st.markdown("""
**Data Sources:**
- Road Network: OpenStreetMap Kathmandu (Geofabrik, 2026)
- Traffic Volumes: JICA Data Collection Survey on Traffic Improvement in Kathmandu Valley
- Simulation: SUMO 1.27.0 via TraCI
""")
