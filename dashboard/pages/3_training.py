"""Page 3 — AI Training Progress"""
import streamlit as st
import plotly.graph_objects as go
import numpy as np
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared import inject_css, load_curve, load_monitors, chart_layout, RESULTS_DIR

st.set_page_config(page_title="Training Progress · Kathmandu Smart Traffic",
                   page_icon="📈", layout="wide")
inject_css()

st.title("📈 How Did the AI Learn?")
st.markdown(
    "The AI practised by running **500,000 simulated signal decisions**, "
    "similar to a student doing thousands of practice exercises. "
    "This page shows whether its performance improved with practice."
)

curve = load_curve()

if curve:
    served     = [r["mean_served"] for r in curve]
    rewards    = [r["mean_reward"] for r in curve]
    reward_std = [r["std_reward"]  for r in curve]
    xs         = [r["timesteps"] if r["timesteps"] else 600_000 for r in curve]
    labels     = [f"{x//1000}K" if x != 600_000 else "Final" for x in xs]

    # Approx avg wait per vehicle ≈ -reward * 1000 / served
    avg_waits = [round(-r * 1000 / max(s, 1)) for r, s in zip(rewards, served)]
    wait_stds = [round(sd * 1000 / max(s, 1)) for sd, s in zip(reward_std, served)]

    # ── Two-column top charts ─────────────────────────────────────────────────
    col1, col2 = st.columns(2)

    # Vehicles served
    fig1 = go.Figure(go.Bar(
        x=labels, y=served,
        marker_color=["#22c55e" if i == int(np.argmax(served)) else "#93c5fd"
                      for i in range(len(served))],
        text=[f"{s:.0f}" for s in served], textposition="outside",
        textfont=dict(size=12),
    ))
    best = int(np.argmax(served))
    fig1.add_annotation(x=labels[best], y=served[best]+8, text="Best ★",
                        showarrow=False, font=dict(color="#16a34a", size=12, weight="bold"))
    chart_layout(fig1, "🚗 Vehicles Served per Test (higher = better)",
                 height=320, xlabel="Training stage", ylabel="Vehicles completed journey")
    fig1.update_layout(showlegend=False)
    col1.plotly_chart(fig1, use_container_width=True)
    col1.caption("200-step test at each checkpoint. Higher = AI cleared more vehicles.")

    # Avg wait per vehicle
    fig2 = go.Figure(go.Scatter(
        x=labels, y=avg_waits, mode="lines+markers",
        line=dict(color="#3b82f6", width=2.5),
        marker=dict(size=8, color="#3b82f6"),
        error_y=dict(type="data", array=wait_stds, color="#94a3b8"),
        name="Avg wait per vehicle",
    ))
    best_w = int(np.argmin(avg_waits))
    fig2.add_annotation(x=labels[best_w], y=avg_waits[best_w]-30,
                        text="Least wait ★", showarrow=True, arrowhead=2,
                        arrowcolor="#22c55e", font=dict(color="#16a34a", size=11))
    chart_layout(fig2, "⏱ Approx. Avg Vehicle Wait per Test (lower = better)",
                 height=320, xlabel="Training stage", ylabel="Approx. avg wait (seconds)")
    fig2.update_layout(showlegend=False)
    col2.plotly_chart(fig2, use_container_width=True)
    col2.caption("Derived from training signal. Lower = less waiting = better performance.")

    st.markdown("""
<div class="warn-box">
<b>Why is the learning curve flat?</b><br>
The simulation used sparse random demand — vehicles spread across 35,000 roads
rarely created heavy queues at the 12 corridor signals. With light traffic,
all policies perform similarly, giving the AI a weak learning signal.
Under realistic Kathmandu peak-hour demand, the curve would show a clearer
improvement. Retraining with calibrated demand is the top recommendation.
</div>
""", unsafe_allow_html=True)

    st.divider()

    # ── Checkpoint table ──────────────────────────────────────────────────────
    st.markdown("### 📋 Results at Each Training Checkpoint")
    import pandas as pd
    rows = []
    for i, (label, s, w, ws) in enumerate(zip(labels, served, avg_waits, wait_stds)):
        rows.append({
            "Training Stage": label,
            "Vehicles Served": f"{s:.0f}",
            "Approx Avg Wait (s)": f"~{w} ± {ws}",
            "Note": "★ Best served" if i == best else ("★ Least wait" if i == best_w else ""),
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

else:
    st.info("No learning_curve.json found. Run `python scripts/eval_curve.py` first.")

st.divider()

# ── Raw training monitor ───────────────────────────────────────────────────────
st.markdown("### 📊 Raw Training Log")
st.markdown("Each episode = ~50 simulated minutes. Lower delay = better.")

patterns = [
    os.path.join(RESULTS_DIR, "*.monitor.csv"),
    os.path.join(RESULTS_DIR, "monitors", "**", "*.monitor.csv"),
]
mon_df = None
for pat in patterns:
    mon_df = load_monitors(pat)
    if mon_df is not None:
        break

if mon_df is not None and "r" in mon_df.columns:
    mon_df = mon_df.sort_values("t").reset_index(drop=True)
    mon_df["episode"]   = range(len(mon_df))
    mon_df["delay_min"] = -mon_df["r"] / 60
    window = max(1, len(mon_df) // 50)

    tab_main, tab_defense = st.tabs(["Main Training Run", "Defense Run (MLP vs TGNN)"])

    with tab_main:
        fig3 = go.Figure()
        fig3.add_trace(go.Scatter(
            x=mon_df["episode"], y=mon_df["delay_min"],
            name="Raw (each episode)", mode="lines",
            line=dict(color="#cbd5e1", width=0.8), opacity=0.5,
        ))
        fig3.add_trace(go.Scatter(
            x=mon_df["episode"],
            y=mon_df["delay_min"].rolling(window, min_periods=1).mean(),
            name="Smoothed average", mode="lines",
            line=dict(color="#3b82f6", width=2.5),
        ))
        chart_layout(fig3, "Corridor Delay Per Training Episode (lower = better)",
                     height=300, xlabel="Episode Number",
                     ylabel="Approx. Corridor Delay (minutes)")
        fig3.update_layout(legend=dict(orientation="h", yanchor="bottom", y=1.02))
        st.plotly_chart(fig3, use_container_width=True)
        st.caption(f"{len(mon_df):,} episodes · {mon_df['_source'].nunique()} workers")

    with tab_defense:
        import glob as _glob
        from shared import DEFENSE_DIR
        mlp_df  = load_monitors(os.path.join(DEFENSE_DIR, "mon_mlp",  "*.monitor.csv"))
        tgnn_df = load_monitors(os.path.join(DEFENSE_DIR, "mon_tgnn", "*.monitor.csv"))
        if mlp_df is not None or tgnn_df is not None:
            fig4 = go.Figure()
            for label, df, col in [("MLP", mlp_df, "#6b7280"), ("TGNN", tgnn_df, "#8b5cf6")]:
                if df is None or "r" not in df.columns: continue
                df = df.sort_values("t").reset_index(drop=True)
                df["ep"] = range(len(df))
                df["dm"] = -df["r"] / 60
                w = max(1, len(df)//30)
                fig4.add_trace(go.Scatter(
                    x=df["ep"], y=df["dm"].rolling(w, min_periods=1).mean(),
                    name=label, mode="lines",
                    line=dict(color=col, width=2),
                ))
            chart_layout(fig4, "Defense Run — MLP vs TGNN Corridor Delay",
                         height=280, xlabel="Episode", ylabel="Approx. Delay (min)")
            st.plotly_chart(fig4, use_container_width=True)
        else:
            st.info("No defense monitor files found.")
else:
    st.info("No training log (monitor.csv) found.")
