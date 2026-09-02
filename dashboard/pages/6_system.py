"""Page 6 — System Overview"""
import streamlit as st
import pandas as pd
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared import inject_css, load_graph, DEFENSE_DIR

st.set_page_config(page_title="System Overview · Kathmandu Smart Traffic",
                   page_icon="🗺️", layout="wide")
inject_css()

st.title("🗺️ How Does the System Work?")
st.markdown("A plain-English guide to the architecture, tools, and design decisions.")

# ── Pipeline diagram ──────────────────────────────────────────────────────────
st.markdown("### 🏗️ The Full Pipeline")
col_pipe, col_stats = st.columns([3, 1])

with col_pipe:
    st.markdown("""
```
Real Kathmandu Road Map (OpenStreetMap data)
              ↓
   SUMO Traffic Simulator  ←────────────────────────────────┐
   12 intersections · synthetic vehicle demand               │
              ↓                                              │
   Traffic Observer — every 5 simulated seconds:            │
   queue length · wait time · speed · vehicle count         │
              ↓                                             Signals applied
   Road Graph (48 nodes, 588 edges)                         via TraCI
              ↓                                              │
   GRU Temporal Memory                                       │
   "What was the queue doing for the last 50 seconds?"       │
              ↓                                              │
   GAT Spatial Attention                                     │
   "Which neighbouring signals matter most right now?"       │
              ↓                                              │
   768-dimensional feature vector                            │
              ↓                                              │
   PPO Reinforcement Learning Policy  ───────────────────────┘
   Outputs: phase index for each of 12 signals
              ↓
   Evaluation & Dashboard
```
""")

with col_stats:
    st.markdown("#### 📍 Network Facts")
    graph = load_graph()
    if graph:
        st.metric("Traffic Signals",  len(graph.get("tls_ids", [])))
        st.metric("Graph Nodes",      len(graph.get("node_lanes", [])))
        st.metric("Road Connections", len(graph.get("edge_index", [])))
        st.metric("Observation Size", "5,808")
    else:
        st.metric("Traffic Signals",  "12")
        st.metric("Graph Nodes",      "48")
        st.metric("Road Connections", "588")
        st.metric("Observation Size", "5,808")

# ── Corridor map ──────────────────────────────────────────────────────────────
corridor_img = os.path.join(DEFENSE_DIR, "corridor_map.png")
if os.path.exists(corridor_img):
    st.divider()
    st.markdown("### 📍 The Kathmandu Corridor")
    st.image(corridor_img,
             caption="12 signalised intersections on the Kathmandu Ring Road corridor "
                     "(road-connected subset, ~2.2 × 0.76 km)",
             use_container_width=True)

obs_img = os.path.join(DEFENSE_DIR, "obs_layout.png")
if os.path.exists(obs_img):
    st.divider()
    st.markdown("### 📐 What the AI 'Sees' at Each Decision")
    col_img, col_txt = st.columns([2, 1])
    with col_img:
        st.image(obs_img,
                 caption="The 5,808-number observation vector: "
                          "48 nodes × 10 time steps × 12 features + 48-dim phase mask",
                 use_container_width=True)
    with col_txt:
        st.markdown("""
**Per node, per time step (12 features):**
- Queue length (stopped vehicles)
- Waiting time accumulated
- Vehicle count on approach
- Mean vehicle speed
- Lane occupancy
- Free-speed ratio

**Plus per-signal (repeated):**
- Current phase (one-hot, 4 values)
- Elapsed phase time
- Is-green flag
""")

st.divider()

# ── Training process ──────────────────────────────────────────────────────────
st.markdown("### 🤖 How the AI Was Trained — Step by Step")
steps_df = pd.DataFrame([
    {"Step": "1", "What happened": "Loaded real Kathmandu road map (OpenStreetMap) into SUMO simulator"},
    {"Step": "2", "What happened": "Generated synthetic vehicle trips (random routes — not real measured traffic)"},
    {"Step": "3", "What happened": "Let the AI control all 12 signals for 50 minutes of simulated time"},
    {"Step": "4", "What happened": "AI scored: −1 pt per second a vehicle waited · +0.5 pts per completed journey"},
    {"Step": "5", "What happened": "Repeated 500,000 times using 12 parallel SUMO workers (Google Colab CPU)"},
    {"Step": "6", "What happened": "AI gradually learned to prioritise phases that clear the largest queues"},
    {"Step": "7", "What happened": "Final model tested against 4 other control strategies, 5 seeds each"},
])
st.dataframe(steps_df, use_container_width=True, hide_index=True)

st.markdown("""
<div class="warn-box">
<b>Important:</b> The road map is real Kathmandu geography from OpenStreetMap.
The vehicle trips are randomly generated — not calibrated to measured
Kathmandu traffic counts. Results are a simulation proof-of-concept,
not a prediction of real-world deployment performance.
</div>
""", unsafe_allow_html=True)

st.divider()

# ── Technologies ──────────────────────────────────────────────────────────────
st.markdown("### 🛠️ Technologies Used")
col_t1, col_t2 = st.columns(2)

with col_t1:
    st.markdown("**Simulation & Control**")
    st.dataframe(pd.DataFrame([
        {"Tool": "SUMO",           "Role": "Traffic microsimulator — virtual Kathmandu road environment"},
        {"Tool": "TraCI (Python)", "Role": "Step-by-step simulation control API"},
        {"Tool": "sumolib",        "Role": "Network file parser for road graph construction"},
    ]), use_container_width=True, hide_index=True)

    st.markdown("**AI & Machine Learning**")
    st.dataframe(pd.DataFrame([
        {"Tool": "PyTorch",            "Role": "Deep learning framework (GRU, Linear layers)"},
        {"Tool": "PyTorch Geometric",  "Role": "Graph neural network (GATConv)"},
        {"Tool": "Stable-Baselines3",  "Role": "PPO reinforcement learning implementation"},
        {"Tool": "Gymnasium",          "Role": "Reinforcement learning environment interface"},
    ]), use_container_width=True, hide_index=True)

with col_t2:
    st.markdown("**Visualisation & Dashboard**")
    st.dataframe(pd.DataFrame([
        {"Tool": "Streamlit",        "Role": "This analytics dashboard"},
        {"Tool": "Leaflet.js + HTML","Role": "Live operational dashboard (real-time map)"},
        {"Tool": "Plotly",           "Role": "Interactive charts in this dashboard"},
    ]), use_container_width=True, hide_index=True)

    st.markdown("**Infrastructure**")
    st.dataframe(pd.DataFrame([
        {"Tool": "Google Colab",  "Role": "Cloud CPU for training (free tier, 12 parallel workers)"},
        {"Tool": "Python 3.10+",  "Role": "Primary programming language"},
        {"Tool": "OpenStreetMap", "Role": "Source of real Kathmandu road topology"},
    ]), use_container_width=True, hide_index=True)

# ── PPO Hyperparameters ───────────────────────────────────────────────────────
st.divider()
with st.expander("⚙️ PPO Hyperparameters (verified from source code)"):
    hp_df = pd.DataFrame([
        {"Parameter": "n_steps",        "Value": "2,048",    "Meaning": "Rollout buffer length per worker"},
        {"Parameter": "batch_size",     "Value": "64",       "Meaning": "Mini-batch size for gradient updates"},
        {"Parameter": "n_epochs",       "Value": "10",       "Meaning": "Update passes per rollout"},
        {"Parameter": "learning_rate",  "Value": "3 × 10⁻⁴","Meaning": "Adam optimiser learning rate"},
        {"Parameter": "gamma",          "Value": "0.99",     "Meaning": "Future reward discount factor"},
        {"Parameter": "gae_lambda",     "Value": "0.95",     "Meaning": "Advantage estimator smoothing"},
        {"Parameter": "clip_range",     "Value": "0.2",      "Meaning": "PPO policy update clipping"},
        {"Parameter": "ent_coef",       "Value": "0.01",     "Meaning": "Entropy regularisation"},
        {"Parameter": "n_workers",      "Value": "12",       "Meaning": "Parallel SUMO environments"},
        {"Parameter": "total_timesteps","Value": "500,000",  "Meaning": "Total training decisions"},
    ])
    st.dataframe(hp_df, use_container_width=True, hide_index=True)
