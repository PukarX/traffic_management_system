# Smart Traffic Signal Control for Kathmandu — Project Concept

**FYP · Asia Pacific University · Pukar Chalise (NP069807)**
Working title: *Smart Traffic Signal Control Using Temporal Graph Networks*

This document explains **what the project is and why it is built the way it is**.
For commands and file-by-file usage see `README.md`; for the recent
signal/gridlock work see `docs/FIX_PLAN_SIGNALS.md`.

---

## 1. The problem

Kathmandu's arterial junctions run mostly **fixed-time** signals — a green split
that was set once and never adapts. When demand shifts (a school lets out, a
protest closes a road, the morning peak builds) the timing is wrong, queues
spill back, and one saturated junction locks its neighbours.

**Adaptive control** — retime every few seconds from what the traffic is
actually doing — is the standard answer, but a real deployment can't be
experimented on. So the project asks a narrower, testable question:

> *Can a control policy learned entirely in simulation, on a real Kathmandu road
> layout, beat a fixed-time baseline on delay and throughput for a connected
> corridor of signals?*

---

## 2. The core idea

Three moving parts:

```
   real road network            microscopic simulator            learned controller
  ┌───────────────────┐        ┌──────────────────────┐        ┌────────────────────┐
  │ OpenStreetMap      │  net   │ SUMO 1.27            │  state │ TGNN encoder        │
  │ Kathmandu extract  │──────▶│  (car-following,     │──────▶│  (GRU + GAT)        │
  │ → netconvert       │        │   lane changing,     │        │        ↓           │
  │ ~46 k nodes        │        │   junction logic)    │◀──────│  PPO policy head   │
  └───────────────────┘        └──────────────────────┘ action └────────────────────┘
                                        ▲  TraCI  ▼
                                 ┌──────────────────────┐
                                 │ KathmanduTrafficEnv  │  Gymnasium API
                                 │ (env/sumo_env.py)    │
                                 └──────────────────────┘
```

1. **Real topology.** A Kathmandu OSM extract is converted to a SUMO network
   with `netconvert`. Signal phases, lane connectivity and geometry are taken
   from the map, not invented.
2. **Microscopic simulation.** SUMO moves individual vehicles (mixed fleet:
   motorcycle, car, microbus, bus, tempo) with realistic car-following and gap
   acceptance. Every 5 simulated seconds the controller may change a phase.
3. **Learned policy.** A reinforcement-learning agent observes the corridor,
   picks a green phase for each signal, and is rewarded for clearing vehicles
   with low delay. Over many simulated hours it learns a control strategy.

The research contribution is **how the agent perceives the corridor**: a
**Temporal Graph Neural Network** that reasons about the signals as a *connected
system* rather than eight independent controllers.

---

## 3. The reinforcement-learning formulation

Implemented as a Gymnasium environment, `env/sumo_env.py :: KathmanduTrafficEnv`,
wrapping SUMO over the TraCI socket.

| Element | Definition |
|---|---|
| **Agent** | one PPO policy controlling **all** corridor signals jointly (centralised) |
| **Action step** | `DELTA_TIME = 5 s` of simulation per decision |
| **Episode** | `MAX_STEPS = 600` steps = 3 000 simulated seconds (~50 min) |
| **Action** | a phase index per signal — `MultiDiscrete([N_PHASES] * n_tls)`. Yellow/all-red indices are masked; a minimum green (`MIN_GREEN`) is enforced so the policy can't strobe |
| **Observation** | a **10-step rolling history** (`HISTORY_STEPS`) of per-lane-group features + per-signal phase state, flattened, with a **green-phase validity mask** appended. Per node: `[queue, wait, count, speed, occupancy, freespeed_ratio]` + `[phase one-hot, elapsed_green, is_green]` |
| **Reward** | `-Σwait/1000  -Σqueue/100  +arrived·0.5  +mean_speed_fraction·0.2` — a dense signal that penalises delay and congestion while positively rewarding vehicles actually *leaving* the corridor |

**Why a 10-step history instead of a recurrent policy?** Stable-Baselines3's PPO
is stateless. Buffering the last 10 frames into the observation gives the policy
sequence context (is this queue growing or draining?) without an LSTM/GRU in the
policy itself — the temporal modelling lives in the feature extractor instead.

---

## 4. Why a Temporal Graph Neural Network

A corridor of signals is a **graph that evolves in time**. Two axes of structure
matter, and the encoder has one component for each.

### 4.1 Spatial — the road graph (Graph Attention)

`graph/road_graph.py` builds a static graph **once**:

- **Nodes are controlled approach lane-groups**, not whole junctions. Congestion
  is lane-level — one lane of an approach can be jammed while its neighbour is
  free — and within-junction conflicts are only visible at approach granularity.
- **Intra-signal edges**: a clique between the lane-groups of the same signal —
  they share one green-time budget, so the encoder must see them together.
- **Inter-signal edges**: a directed edge `A → B` when vehicles leaving approach
  `A` can reach approach `B` of the next controlled signal (walked from SUMO's
  lane-connection graph, stopping at the first controlled approach — the
  1-junction coordination scale).

A **Graph Attention Network (GAT)** passes messages along these edges, so each
signal's embedding is informed by its upstream feeders and downstream receivers.
This is what lets the policy coordinate — e.g. hold a green because a platoon is
arriving from the junction behind.

### 4.2 Temporal — the traffic time series (GRU)

Before the spatial step, a single-layer **GRU** runs over the 10-step history for
every node, fusing each approach's recent trajectory into one embedding. Queues
that are *building* and queues that are *clearing* look different to the policy
even at the same instantaneous length.

### 4.3 The pipeline (`models/tgnn_extractor.py`)

```
flat obs (B, T·N·F + mask)
   │  reshape + per-node MLP           → (T, B·N, hidden)
   ▼
GRU over T steps (temporal fusion)     → (B·N, hidden)
   ▼
GAT over the static road graph         → (B·N, hidden)   [B graphs batched as one]
   ▼
mean-pool each signal's lane-groups    → per-TLS features
   ▼
flatten → 768-dim vector → PPO policy & value heads
```

Config used for the trained checkpoint: `GRU(32)` + `GATConv(32 × 2 heads)`,
`use_layer_norm=False` (the saved defence models predate the LayerNorm/residual
additions).

---

## 5. Two controllers, on purpose

The repo contains **two independent controllers**. They serve different goals and
must not be confused.

| | **TGNN + PPO** (the research) | **Queue-actuated** (the live demo) |
|---|---|---|
| Where | `env/sumo_env.py`, `models/`, `scripts/train_parallel.py`, `scripts/evaluate.py`, `scripts/render_demo_video.py` | `scripts/demo_web.py :: QueueActuatedController` |
| Signals | legacy 12-signal `LEGACY_CORRIDOR_TLS` (Koteshwor area, ~2.2 × 0.76 km) — the set the checkpoints were trained on | the geographically-verified 8-signal Tinkune → New Baneshwor → Maitighar → Thapathali → Tripureshwor corridor (`data/corridor.json`) |
| Method | learned policy, deep RL | hand-written heuristic: longest queue gets green; green holds while its queue is non-empty; min/max-green + starvation + all-red clearance bounds |
| Model? | yes — `ppo_kathmandu_parallel_final.zip` | **no model at all** |
| Purpose | answer the research question, produce the evaluation | an interactive, robust, always-flowing corridor to *show* adaptive control live |

**Why the demo doesn't use the trained model:** the model is trained for a
fixed 50-minute horizon on a different 12-signal set, has a documented
phase-coverage limitation (§7), and is not built to run indefinitely under
arbitrary user-injected demand. The queue-actuated controller is simple, has no
horizon, recovers from anything, and makes the *idea* of "green follows the
queue" legible on screen. The trained model's behaviour is shown separately as a
rendered video (`scripts/render_demo_video.py`) and as evaluation numbers.

---

## 6. How it is evaluated

`scripts/evaluate.py` — **5 policies × 5 seeds × 600 steps** on the 12-signal
corridor. Seeds vary car-following noise; the demand file is fixed.

| Policy | What it is |
|---|---|
| `fixed_time` | untuned pre-timed reference (~30 s rotating green). A **floor**, not the real-world status quo. |
| `random` | uniform-random phase each step |
| `max_pressure` | adaptive queue-pressure baseline (Pickett-style) |
| `rl_det` | trained PPO, greedy/argmax |
| `rl_stoch` | trained PPO, sampled (matches training distribution) |

**Headline result (`rl_stoch` vs `fixed_time`):** **+9 % throughput**, **−31 %
average wait**, best of all five policies on both. `rl_det` collapses (argmax
freezing on an observation that under-represents phase state) — a real,
documented failure mode, not hidden.

**Honesty about significance:** with n = 5 seeds the exact paired permutation
test bottoms out at p ≈ 0.031; the observed p ≈ 0.062 means 4 of 5 seeds
favoured the RL policy. The effect is consistent but **underpowered** — 6+ seeds
are needed for p < 0.05. This is stated in `results/evaluation_report.md` rather
than glossed.

---

## 7. Known limitations (stated, not hidden)

- **Action space capped at 4 phases.** `N_PHASES = 4` — junctions with more green
  phases have the extras unreachable and unobservable. Fixing it needs a ragged
  per-junction action space + a full retrain (future work).
- **Phase-coverage failures.** On some junctions the learned policy starves a
  movement (the J8/J11 finding). The remediation — a runtime minimum-service /
  phase-recency override — is implemented for the demo path and documented.
- **`rl_det` deterministic collapse.** The observation under-represents current
  phase, so greedy rollout can freeze. `rl_stoch` is the policy that works.
- **Sample size.** n = 5 seeds; results are directionally clear but not
  statistically confirmable.
- **Fused mega-junctions in the base network.** `netconvert --junctions.join`
  merged co-located OSM signal nodes at New Baneshwor / Thapathali into single
  8–12-phase signals with unrealistically short interiors. For the live demo
  this was fixed by rebuilding a small corridor-only net with
  `--junctions.join-dist 3 --tls.join false` (`data/kathmandu_corridor.net.xml`);
  the 12-signal RL net is unchanged. See `docs/FIX_PLAN_SIGNALS.md`.
- **Out of scope (documented future work):** MaskablePPO with a phase-recency
  action mask, multi-agent RL, curriculum learning, calibrated/held-out demand.

---

## 8. Where each concept lives

| Concept | File(s) |
|---|---|
| RL environment (state / action / reward / episode) | `env/sumo_env.py` |
| Temporal + spatial encoder | `models/tgnn_extractor.py` |
| Static road graph (nodes = lane-groups, intra/inter-signal edges) | `graph/road_graph.py`, `results/road_graph.json` |
| Training (PPO, parallel SUMO workers) | `scripts/train_parallel.py` |
| Evaluation (5 × 5, baselines, failure analysis) | `scripts/evaluate.py`, `results/evaluation_report.md` |
| Trained checkpoint | `results/defense/models_tgnn/ppo_kathmandu_parallel_final.zip` |
| RL policy → video | `scripts/render_demo_video.py` |
| Live demo controller + HTTP API | `scripts/demo_web.py` |
| Demo corridor definition | `scripts/build_corridor.py` → `data/corridor.json` |
| Demo UIs | `scripts/dashboard.html` (2D), `frontend-3d/` (3D digital twin), `dashboard/visualise.py` (Streamlit analytics) |
| Signal/gridlock diagnosis & fixes | `docs/FIX_PLAN_SIGNALS.md` |

---

## 9. One-paragraph summary

A Kathmandu OSM extract is turned into a SUMO microsimulation of a connected
signal corridor. A PPO reinforcement-learning agent controls all the signals
jointly; it perceives the corridor through a Temporal Graph Neural Network that
fuses each approach's recent time series (GRU) with the road topology between
signals (Graph Attention), so the policy can coordinate rather than act
locally. Against an untuned fixed-time baseline the learned policy delivers ~9 %
more throughput and ~31 % less waiting time, with limitations and an
underpowered significance test reported honestly. Alongside the research
pipeline, an interactive web demo runs a simple queue-actuated controller on a
geographically-verified 8-signal corridor to make the "green follows the queue"
idea visible and let a presenter push traffic through it live.
