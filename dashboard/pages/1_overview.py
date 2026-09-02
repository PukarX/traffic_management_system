"""Page 1 — Home & Key Results"""
import streamlit as st
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared import inject_css, load_eval, POLICIES, POLICY_LABELS, POLICY_DESC, POLICY_COLORS

st.set_page_config(page_title="Home · Kathmandu Smart Traffic", page_icon="🏠", layout="wide")
inject_css()

st.title("🚦 Kathmandu Smart Traffic Signal Control")
st.markdown(
    "An AI system that learned to control **12 traffic signals** in Kathmandu's "
    "Ring Road corridor to reduce waiting time and move more vehicles through. "
    "Trained using Reinforcement Learning — the AI practised in simulation "
    "500,000 times before being tested against traditional signal plans."
)

data = load_eval()

if not data:
    st.warning("No evaluation data found. Run `python scripts/evaluate.py` first.")
    st.stop()

rl  = data["rl_stoch"]
fx  = data["fixed_time"]
rl_wait  = rl["avg_wait_time_s"]["mean"];   fx_wait  = fx["avg_wait_time_s"]["mean"]
rl_thru  = rl["total_throughput"]["mean"];  fx_thru  = fx["total_throughput"]["mean"]
rl_speed = rl["avg_speed_mps"]["mean"];     fx_speed = fx["avg_speed_mps"]["mean"]
rl_queue = rl["avg_queue_length"]["mean"];  fx_queue = fx["avg_queue_length"]["mean"]
wait_red  = (fx_wait - rl_wait) / fx_wait * 100
thru_imp  = (rl_thru - fx_thru) / fx_thru * 100
queue_red = (fx_queue - rl_queue) / fx_queue * 100

# ── Headline banner ───────────────────────────────────────────────────────────
st.markdown(f"""
<div style="background:linear-gradient(135deg,#16a34a,#166534);
     border-radius:14px;padding:28px 32px;margin:12px 0 20px;color:white;">
  <div style="font-size:13px;font-weight:600;opacity:.8;letter-spacing:.05em;
       text-transform:uppercase;margin-bottom:6px">
    KEY RESULT — Computer Simulation · 12 Kathmandu Intersections · 50-min episodes
  </div>
  <div style="font-size:48px;font-weight:900;letter-spacing:-1px;line-height:1.1">
    {wait_red:.1f}% less waiting time
  </div>
  <div style="font-size:16px;opacity:.9;margin-top:10px;line-height:1.8">
    🕐 Wait: <b>{fx_wait:.0f}s</b> (fixed timer) → <b>{rl_wait:.0f}s</b> (AI) — saves <b>{fx_wait-rl_wait:.0f} seconds</b> per vehicle<br>
    🚗 Vehicles served: <b>{fx_thru:.0f}</b> (fixed) → <b>{rl_thru:.0f}</b> (AI) — <b>{rl_thru-fx_thru:.0f} more vehicles</b> cleared<br>
    📉 Queue length reduced by <b>{queue_red:.1f}%</b> &nbsp;·&nbsp; 🏎️ Speed: <b>{rl_speed:.1f} m/s</b> vs <b>{fx_speed:.1f} m/s</b>
  </div>
  <div style="font-size:11px;opacity:.65;margin-top:10px">
    ⚠️ Simulation only · Road topology from real OpenStreetMap · Vehicle demand is synthetic
  </div>
</div>
""", unsafe_allow_html=True)

# ── KPI row ───────────────────────────────────────────────────────────────────
c1, c2, c3, c4 = st.columns(4)
c1.metric("Waiting Time Saved",    f"{fx_wait - rl_wait:.0f} s",
          delta=f"{wait_red:.1f}% reduction",
          help="Seconds per vehicle the AI saved vs fixed-timer.")
c2.metric("Extra Vehicles Served", f"+{rl_thru - fx_thru:.0f}",
          delta=f"{thru_imp:.1f}% more than fixed timer",
          help="Additional vehicles that completed their journey per episode.")
c3.metric("AI Avg Wait",           f"{rl_wait:.0f} s",
          delta=f"vs {fx_wait:.0f}s (fixed timer)", delta_color="inverse",
          help="Lower is better.")
c4.metric("Queue Reduction",       f"{queue_red:.1f}%",
          delta=f"{rl_queue:.3f} vs {fx_queue:.3f} veh/lane",
          help="Smaller queues = less road space wasted.")

st.divider()

# ── Plain-language interpretation ─────────────────────────────────────────────
st.markdown("### 💬 What these numbers mean in plain terms")
col_a, col_b = st.columns(2)
with col_a:
    st.markdown(f"""
<div class="plain-box">
<b>For a commuter:</b> Under fixed-timer signals you wait about
<b>{fx_wait/60:.1f} minutes</b> on average. With the AI that drops to
<b>{rl_wait/60:.1f} minutes</b> — saving roughly
<b>{(fx_wait - rl_wait)/60:.1f} minute(s)</b> per vehicle per corridor pass.
</div>
""", unsafe_allow_html=True)
with col_b:
    st.markdown(f"""
<div class="info-box">
<b>For the corridor:</b> {rl_thru:.0f} vehicles finished their journey vs
{fx_thru:.0f} under fixed timing — <b>{rl_thru - fx_thru:.0f} more vehicles</b>
cleared the network per 50-minute episode. That compounds across thousands of
daily journeys.
</div>
""", unsafe_allow_html=True)

st.divider()

# ── Policy summary cards ──────────────────────────────────────────────────────
st.markdown("### 📋 All 5 Methods Tested")
st.markdown("Same simulated Kathmandu network, same traffic, 5 independent test runs each:")

for pol in POLICIES:
    if pol not in data:
        continue
    d = data[pol]
    w = d["avg_wait_time_s"]["mean"]
    t = d["total_throughput"]["mean"]
    q = d["avg_queue_length"]["mean"]
    s = d["avg_speed_mps"]["mean"]
    is_best = pol == "rl_stoch"
    border  = "border:2px solid #22c55e;" if is_best else ""
    bg      = "background:rgba(34, 197, 94, 0.1);" if is_best else ""
    st.markdown(f"""
<div class="policy-card" style="{border}{bg}">
  <b style="font-size:15px;color:#f8fafc">{POLICY_LABELS[pol]}</b>
  &nbsp;&nbsp;<span style="color:#94a3b8;font-size:12px">{POLICY_DESC[pol]}</span><br>
  <span style="font-size:13px;line-height:2.2;color:#cbd5e1">
    ⏱ <b>Avg wait:</b> {w:.0f}s &nbsp;|&nbsp;
    🚗 <b>Vehicles cleared:</b> {t:.0f} &nbsp;|&nbsp;
    📉 <b>Queue:</b> {q:.3f} veh/lane &nbsp;|&nbsp;
    🏎️ <b>Speed:</b> {s:.1f} m/s
  </span>
</div>
""", unsafe_allow_html=True)
