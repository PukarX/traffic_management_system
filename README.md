# Kathmandu Smart Traffic Control System

A reinforcement learning-based adaptive traffic signal controller for Kathmandu, Nepal.
Uses SUMO for microscopic simulation, a Temporal Graph Neural Network (TGNN) for
spatiotemporal feature extraction, and Stable Baselines3 PPO as the RL algorithm.

**FYP — APU — Pukar Chalise NP069807**

---

## Overview

The system learns to control 12 road-connected traffic signals in a ~2.2 × 0.76 km
urban corridor using deep reinforcement learning.  A **Temporal Graph Neural Network**
(GRU + Graph Attention Network) encodes both the time-series of each intersection's
lane-level traffic state and the spatial road topology between signals, producing a
768-dimensional feature vector that the PPO policy head uses to select signal phases.

### Technology stack

| Layer | Technology |
|---|---|
| Traffic simulation | SUMO 1.27.0 (microscopic, TraCI interface) |
| RL algorithm | PPO (Stable Baselines3) |
| Feature extractor | TGNN: GRU(32) + GATConv(32×2 heads) |
| Road network | OpenStreetMap Kathmandu (Geofabrik 2026) |
| Graph library | PyTorch Geometric |
| Environment API | Gymnasium |

### Key design decisions
- **Connected corridor** (12 signals) rather than scattered city-wide TLS, so the
  road graph has meaningful spatial edges for the GNN.
- **10-step temporal history** buffered in the observation so the stateless SB3
  policy has sequence context without a recurrent architecture.
- **Green-phase validity mask** appended to the observation prevents the policy from
  selecting yellow/all-red phases as deliberate actions.
- **Subscription-based TraCI** (batch lane reads) cuts per-step TraCI calls by ~5×
  compared to individual `getLaneVariable` calls.

---

## Controlled Intersections — Corridor Set (12 signals)

| # | SUMO ID | Area |
|---|---|---|
| 0 | 1825190201 | Central corridor |
| 1 | 2168884088 | Central corridor |
| 2 | 2168897190 | Central corridor |
| 3 | 3486910243 | Central corridor |
| 4 | 360715515  | Central corridor |
| 5 | 6989026426 | Central corridor |
| 6 | 7653770767 | Central corridor |
| 7 | cluster_10979986426_8651544309 | Central corridor |
| 8 | cluster_2168884076_360715521_5310844689 | Central corridor |
| 9 | cluster_2177065942_2177065949 | Central corridor |
|10 | cluster_2177065994_2177065996 | Central corridor |
|11 | cluster_3499457560_9078305977 | Central corridor |

> A legacy 10-signal scattered set (CITY_TLS) is also supported for back-compat,
> but the TGNN model requires the corridor set because the scattered set has no
> meaningful road edges between signals.

---

## Setup

### Prerequisites
- macOS or Linux (tested on macOS, Python 3.11+)
- SUMO ≥ 1.19 (`brew install sumo` on macOS)
- 8 GB+ RAM (16 GB recommended)

### Installation

```bash
git clone <repository-url>
cd smart-traffic-kathmandu

python3 -m venv venv
source venv/bin/activate

pip install -r requirements.txt

# Verify SUMO
sumo --version
echo $SUMO_HOME
```

### requirements.txt

```
stable-baselines3>=2.3
torch>=2.1
torch-geometric>=2.5
gymnasium>=0.29
traci
sumolib
eclipse-sumo
numpy
psutil
streamlit
plotly
pandas
matplotlib
```

---

## Usage

### Pre-defense checklist (run this first!)

```bash
source venv/bin/activate
python3 scripts/defense_checklist.py
```

This checks that all required files exist, SUMO is reachable, the model loads,
and the environment resets without errors. Fix any FAIL items before presenting.

### Live web dashboard (the main demo)

```bash
source venv/bin/activate
python3 scripts/demo_web.py
# Opens http://localhost:8888 automatically

# With a specific model:
python3 scripts/demo_web.py \
  --model results/defense/models_tgnn/ppo_kathmandu_parallel_final.zip \
  --tls-set corridor

# Longer run for presentation:
python3 scripts/demo_web.py --steps 1200
```

> **NEVER pass `--deterministic`** during the presentation.  The deterministic
> (greedy) rollout freezes every signal on one phase and produces a 7× worse
> result than the fixed-time baseline.  The default stochastic rollout is correct.

**Dashboard tabs:**
- **Overview** — live KPIs, simulation progress, system architecture diagram
- **Live Metrics** — 4-panel sparkline charts, fleet breakdown
- **Intersections** — per-signal queue / wait / speed table
- **Model** — TGNN architecture, 5-policy evaluation results, MLP vs TGNN ablation

### Streamlit analytics dashboard

```bash
source venv/bin/activate
streamlit run dashboard/visualise.py
# Opens http://localhost:8501
```

### Build the road graph (one-time, already done)

```bash
python3 scripts/build_graph.py
# Writes results/road_graph.json (~1 MB)
```

### Training (Colab recommended — CPU-bound, heats up laptops)

```bash
# Full parallel training — use on Colab or a machine with good cooling
python3 scripts/train_parallel.py \
  --n-workers 4 \
  --features tgnn \
  --total-timesteps 500000 \
  --save-dir results/models

# Short local test run (smoke test only, not enough steps to converge)
python3 scripts/train_parallel.py \
  --n-workers 2 \
  --total-timesteps 10000 \
  --save-dir results/models
```

> `train_city.py` and `train_local.py` exist but do not call `model.learn()` —
> they do not actually train the policy.  Use `train_parallel.py` only.

### Evaluation (5-policy, 5-seed)

```bash
python3 scripts/evaluate.py --seeds 5 --steps 600
# Writes results/evaluation.json and results/evaluation_report.md
```

### Defense demo figures

```bash
python3 scripts/demo_defense.py --steps 300
# Writes results/defense/ablation_mlp_vs_tgnn.png etc.
```

---

## Project Structure

```
.
├── env/
│   └── sumo_env.py              # Gymnasium RL environment (single source of truth)
├── models/
│   ├── tgnn_extractor.py        # SB3 BaseFeaturesExtractor — GRU + GAT pipeline
│   └── tgn.py                   # Original TGN prototype (not used in training)
├── graph/
│   └── road_graph.py            # Static road graph builder + loader
├── scripts/
│   ├── demo_web.py              # Live web dashboard (main presentation entry point)
│   ├── dashboard.html           # Frontend HTML/JS/CSS served by demo_web.py
│   ├── defense_checklist.py     # Pre-defense self-test
│   ├── train_parallel.py        # Correct training harness (SubprocVecEnv + model.learn)
│   ├── evaluate.py              # 5-policy multi-seed evaluation
│   ├── build_graph.py           # One-shot road graph builder
│   ├── demo_defense.py          # MLP vs TGNN comparison figures
│   └── eval_curve.py            # Learning curve across checkpoints
├── dashboard/
│   └── visualise.py             # Streamlit analytics dashboard
├── data/
│   ├── kathmandu.net.xml        # SUMO road network (307 MB)
│   ├── kathmandu.rou.xml        # Vehicle routes
│   └── kathmandu.sumocfg        # SUMO config
├── results/
│   ├── road_graph.json          # Prebuilt corridor graph (48 nodes, 66+ edges)
│   ├── evaluation.json          # 5-policy evaluation results
│   ├── evaluation_report.md     # Detailed evaluation report with failure analysis
│   ├── learning_curve.json      # Reward at each training checkpoint
│   ├── defense/                 # Models, monitors, and figures for defense
│   └── models/                  # Training checkpoints
├── colab_train_parallel.ipynb   # Primary Colab training notebook
└── docs/
    └── defense_notes.md         # Q&A preparation for the defense panel
```

---

## RL Agent Design

### Observation Space

| Field | Dimensions | Description |
|---|---|---|
| History buffer | 10 × 48 × 12 = 5 760 | 10-step rolling window of 48 lane-group nodes × 12 features each |
| Green-phase mask | 12 × 4 = 48 | Binary: 1 = valid green phase, 0 = yellow/all-red |
| **Total** | **5 808** | Flat float32 vector |

**12 features per node per step:**

| # | Feature | Normalisation |
|---|---|---|
| 0 | Queue length (halting vehicles) | ÷ 50 |
| 1 | Waiting time | ÷ 300 s |
| 2 | Vehicle count | ÷ 100 |
| 3 | Mean speed | ÷ 14 m/s |
| 4 | Lane occupancy | 0–1 |
| 5 | Free-speed ratio (speed / max_speed) | 0–1 |
| 6–9 | Phase one-hot (4 dims) | {0, 1} |
| 10 | Elapsed green time | ÷ 120 s |
| 11 | Is-green flag | {0, 1} |

### Action Space

`MultiDiscrete([4] × 12)` — one phase index (0–3) per TLS.
Invalid phases (yellow, all-red) are blocked in `env.step()` via `_green_phases`;
the action is silently ignored and the current phase is held.

### Reward Function

```python
reward = (
    -total_waiting_time / 1000.0    # dominant signal: minimise wait
    - total_queue       / 100.0     # queue penalty (fires on sparse demand)
    + vehicles_arrived  * 0.5       # throughput bonus
    + mean_speed_ratio  * 0.2       # smooth-flow bonus
)
```

### TGNN Feature Extractor

```
Input (B, 5808)
  → slice history: (B, 5760) → reshape (10, B×48, 12)
  → fc_in: Linear(12→32) + ReLU + LayerNorm
  → GRU(32→32, batch_first=False): take last step  →  (B×48, 32)
  → residual + LayerNorm
  → [build torch_geometric Batch: B disconnected graphs of 48 nodes]
  → GATConv(32 → 32, heads=2, concat=True) + ReLU + LayerNorm  →  (B×48, 64)
  → per-TLS mean-pool (4 nodes → 1)  →  (B, 12, 64)
  → flatten  →  (B, 768)
```

### PPO Hyperparameters

| Param | Value |
|---|---|
| n_steps | 2 048 |
| batch_size | 64 |
| n_epochs | 10 |
| learning_rate | 3e-4 |
| gamma | 0.99 |
| gae_lambda | 0.95 |
| clip_range | 0.2 |
| ent_coef | 0.01 |

---

## Evaluation Results (5 policies × 5 seeds × 600 steps)

| Policy | Total Reward | Avg Wait (s) | Throughput | vs Fixed |
|---|---|---|---|---|
| Fixed Time | −7 896 ± 269 | 329 ± 11 | 1 038 ± 51 | baseline |
| Random | −5 019 ± 1 075 | 209 ± 45 | 1 049 ± 45 | +36% |
| Max Pressure | −11 603 ± 197 | 483 ± 8 | 1 033 ± 52 | −47% |
| **RL (stoch.)** | **−5 418 ± 1 131** | **226 ± 47** | **1 132 ± 18** | **+31%** |
| RL (det.) | −55 690 ± 9 345 | 2 320 ± 389 | 1 019 ± 54 | −605% |

**Key findings:**
- RL (stochastic) achieves **+31% reward** and **+9% throughput** vs the untuned fixed-time baseline.
- Paired permutation test: **p = 0.062** (borderline; n=5 seeds gives a resolution floor of 1/32 ≈ 0.031).
- RL (stochastic) and random are close in absolute reward (−5 418 vs −5 019) because demand
  is too sparse — both policies see near-zero queues and any phase choice produces similar wait times.
- RL (deterministic) collapses: greedy argmax freezes each signal on a single phase (often
  yellow/all-red) for the entire episode because the policy has no memory of which phase it is
  already in.  This is a known limitation; the fix is `sb3-contrib MaskablePPO`.

See `results/evaluation_report.md` for the full failure-mode analysis.

---

## Performance & Hardware Notes

| Metric | Value |
|---|---|
| Training speed | ~0.17–0.2 steps/s (CPU-bound: SUMO/TraCI) |
| 500 K steps wall-clock | ~4–6 h (Colab, 12 SubprocVecEnv workers) |
| Net parse time (cold) | ~30–60 s (307 MB .net.xml, OS page cache) |
| Demo startup time | ~15–30 s (warm cache), ~60–90 s (cold) |
| TraCI calls per step | ~5 simulation steps × subscription batch (no per-lane round-trips) |

Training is **SUMO/TraCI-bound, not GPU-bound**.  Running `--n-workers` above the
number of physical CPU cores provides no benefit and will heat up the laptop.
For local testing use `--n-workers 2`; for Colab use `--n-workers 12`.

---

## Troubleshooting

```bash
# Kill stale SUMO processes
pkill -f "sumo"; pkill -f "demo_web"

# Check model loads
python3 -c "
from stable_baselines3 import PPO
m = PPO.load('results/defense/models_tgnn/ppo_kathmandu_parallel_final.zip')
print('OK — obs space:', m.observation_space.shape)
"

# Check environment resets
python3 -c "
from env.sumo_env import KathmanduTrafficEnv
e = KathmanduTrafficEnv(port=55999, max_steps=2)
obs, _ = e.reset(seed=0)
print('obs shape:', obs.shape)  # should be (5808,)
e.close()
"
```

---

## References

- Schulman et al., "Proximal Policy Optimization Algorithms", arXiv 2017
- Veličković et al., "Graph Attention Networks", ICLR 2018
- Wang et al., "STMARL: A Spatio-Temporal Multi-Agent RL Approach for Cooperative
  Traffic Light Control", IEEE TMC 2022
- Eclipse SUMO — https://www.eclipse.org/sumo
- Stable Baselines3 — https://stable-baselines3.readthedocs.io
- PyTorch Geometric — https://pytorch-geometric.readthedocs.io
- JICA Kathmandu Valley Traffic Study, 2020
