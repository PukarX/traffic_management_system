# FYP Defence — Speaker Notes & Explanation

**Project:** Smart Traffic Signal Control using Temporal Graph Neural Networks and Reinforcement Learning
**Student:** Pukar Chalise (NP069807) · **Supervisor:** Mr Rajeev Poudel · **Second Marker:** Mr Omkar Basnet

**Companion file:** `FYP_DEFENCE_PRESENTATION_Pukar_Chalise.pptx` (25 slides; every slide has these notes in its Notes pane).

---

## How the session runs (APU format)

| Segment | Time | What |
|---|---|---|
| Slides | ~15 min | 25 slides below — do **not** read them; speak from the explanation |
| Software demo | ~25 min | `python3 scripts/demo_2min.py` (time-boxed) or `scripts/demo_web.py` |
| Q&A | ~20 min | Based on the report — see "Anticipated questions" at the end |

**Slide rule:** keep to ~5 words × 5 lines. The words on the slide are cues; the value is in what you *say*.

---

## The 60-second version (memorise this)

> Kathmandu's roads are gridlocked and its signals are fixed-time or manual — they can't adapt and they don't coordinate. I built a simulation-based adaptive controller: a **GRU+GAT temporal graph encoder** turns 50 seconds of per-lane traffic history into a compact feature vector, and a **single centralised PPO policy** uses it to set the phase of **all 12 corridor signals at once**. Trained on the real OpenStreetMap Kathmandu network in SUMO with 12 parallel simulators. In the standard 600-step test it cut **average waiting time by 31.4%** and raised **throughput by 9.0%** versus fixed-time. I then stress-tested it: a long-horizon run exposed **phase starvation** at two junctions caused by the reward having no minimum-service constraint — found by my own monitoring tools. Fix is known (MaskablePPO + phase-recency mask). Everything is simulation-based; no real-world claim.

---

## Slide-by-slide

### 1 — Title
Introduce yourself, the title, supervisor and second marker. Set expectations in one sentence: **simulation-based proof of concept; every number is measured inside SUMO; no real-world hardware claim.** Say the running order (slides → demo → Q&A).

### 2 — Roadmap
Just a map of the talk. Tell them you'll spend most time on two places: the **design of the four coupled components**, and the **results including the failure modes** — because the honest failure analysis is one of the strongest parts of the project.

### 3 — Problem Statement: congestion
- 3M+ people, pre-motorisation road layout, vehicles growing ~10%/year.
- **Bowl-shaped valley** → few arterials funnel everything through a handful of junctions → one junction failing **cascades network-wide within minutes**.
- My survey (n=33): **78.8%** rate congestion 4–5/5; peak commute 46–60 min vs off-peak ≤20 min (3× penalty).
- World Bank: congestion costs developing economies **2–5% of GDP/year** — this is an economic problem.

### 4 — Problem Statement: why current control fails
Three failures:
1. **Fixed-time / manual** — designed for average demand, can't adapt (48.5% of respondents say signals "rarely" adapt).
2. **No coordination** — each junction solved in isolation, but a green wave arrives at the next junction as a platoon within 1–3 cycles.
3. **No temporal awareness** — even research systems (CoLight, MPLight) act on a single snapshot; can't "see" a queue building.

**Research gap:** no published system combines temporal-graph encoding **+** centralised RL **+** evaluation on a real South-Asian OSM network. That gap defines the project.

### 5 — Aim & Objectives
**Aim:** build and rigorously evaluate a simulation-based adaptive controller (temporal-spatial graph encoder + centralised RL) to cut average waiting time below an un-tuned fixed-time baseline.

Four SMART objectives, each tied to a **verifiable artefact**:
- **O1** Road graph — 48 nodes, 588 edges (`results/road_graph.json`).
- **O2** TGNN encoder — GRU+GAT → 768-dim, SB3-compatible.
- **O3** Centralised PPO — joint `MultiDiscrete([4]×12)`, 12 parallel SUMO envs, 500k steps on Colab CPU.
- **O4** Evaluation — 5 policies × 5 seeds, exact permutation test, long-horizon diagnostic.

They're **sequential** — each unlocks the next.

### 6 — Functionality
Closed loop every **5 simulated seconds**:
SUMO per-lane state (via TraCI) → **5,808-dim observation** (10-step history) → **TGNN → 768-dim** → **centralised PPO → 12 phase choices at once** → TraCI applies phases → reward (training only).
Plus: **live operational dashboard** (corridor map, per-junction wait/queue/phase) and a **stall detector + phase-history analyser** for diagnosis.

### 7 — Primary Research: survey
22-question questionnaire, 33 complete responses.
- 78.8% congestion severe/very severe.
- 39.4% say manual/fixed-time is dominant.
- 48.5% agree congestion propagates between junctions → supports coordination.
- 48.5% "signals rarely adapt"; 45.5% rate explainability important → **dashboard is a deliverable, not an add-on**.
- Worst junctions: **Chabahil, Koteshwor, Kalanki** — all inside the chosen corridor.
- **Limitation (say it yourself):** online convenience sample, skews young, **no traffic police**.

### 8 — Primary Research: experts + traceability
3 semi-structured interviews:
- **Expert A** (operations): timings unadjusted since install; no sensor infrastructure.
- **Expert B** (planning): **starvation/fairness** is a known RL failure — needs minimum-service guarantee.
- **Expert C** (ITS research): explainability & operator trust decide adoption.

Every requirement traces **finding → requirement → design → code → evidence**. Two examples:
- Q14 "congestion propagates" → centralised PPO → **+9.0% throughput**.
- Expert B "starvation" → stall detector → **J8/J11 failures identified**.

### 9 — Academic Research
Four overlapping generations: Webster fixed-time → SCOOT/SCATS rule-based → isolated deep RL → graph RL.
- **IntelliLight (2018)** — DQN, single junction, no coordination.
- **PressLight (2019)** — max-pressure reward.
- **CoLight (2019)** — first GAT inside an RL controller.
- **MPLight (2020)** — shared GNN, 2,510 junctions, but single-step / no temporal.
- **Liu et al. (2023)** — GRU+GAT for *forecasting* → architectural precedent for my encoder.
Nepal / South Asia essentially **absent** from the evaluation literature.

### 10 — Design: architecture
Nine-layer closed loop. Static topology from real OSM Kathmandu (via `netconvert`, ~46,286 nodes). 12-signal corridor ≈ 2.2×0.76 km; every signal has 8–11 in-set neighbours → real graph structure.
**Training path:** 12 `SubprocVecEnv` SUMO workers → PPO rollouts.
**Inference path:** single env, forward pass only, no gradient updates.
Δt = 5 s, episode = 600 steps (~50 min), MIN_GREEN = 10 s enforced by the environment.

### 11 — Design: Road Graph (O1)
Key decision: **lane-group node** — each controlled approach lane is its own node. 12 signals × 4 = **48 nodes**. **588 directed edges**:
- **intra-TLS clique** — within-junction phase conflicts.
- **inter-TLS edges** via BFS over SUMO **lane connectivity** (real flow paths, not straight-line distance).
Edge attributes: path length, downstream speed, downstream lane count. Built once → `road_graph.json` is the single source of truth for node ordering.

### 12 — Design: Observation & TGNN Encoder (O2)
Observation = 48 nodes × 10 steps × 12 features + 48-dim phase mask = **5,808**.
- 6 lane features: queue, wait, count, speed, occupancy, freespeed ratio.
- 6 phase features: phase one-hot (4), elapsed green, is-green. All normalised 0–1.

Encoder, 5 stages: reshape → per-step MLP(12→32) → **GRU(32)** over 10 steps (queue building / clearing / platoon arriving) → **GAT(32→32, 2 heads)** spatial message passing → per-signal mean-pool → concat → **768-dim** (12 × 64).

**Be precise:** this is a **GRU+GAT discrete-time encoder inspired by temporal graph learning** — *not* an implementation of the Rossi et al. continuous-time TGN. The road topology is static; only node features change.

### 13 — Design: Centralised PPO & Reward (O3)
One shared PPO policy sees the whole corridor and outputs all 12 phase decisions in one forward pass → coordination is implicit.
Action space `MultiDiscrete([4]×12)`.
**Why PPO:** DQN would need 4¹² ≈ 17M joint actions (infeasible); SAC is continuous-only; per-signal agents bring MARL credit-assignment. PPO+MultiDiscrete avoids all three and is native in SB3.
**Reward:** `−Σwait/1000 − Σqueue/100 + arrivals×0.5 + speed_frac×0.2` — moved from 1 term to 4 after a single waiting-time term gave a **flat learning curve**.
Hyper-params: lr 3e-4, γ 0.99, GAE-λ 0.95, clip 0.2, ent 0.01.

### 14 — Implementation: the difficult parts
1. **Batched GAT inside SB3** — SB3 hands you flat vectors; GAT wants a node matrix + edge list. Fix: stack *B* graph copies into one disconnected graph → **one** GAT kernel call per batch instead of *B* sequential calls.
2. **12 parallel SUMO subprocesses**, each on its own TraCI port. Bottleneck is SUMO physics, not the net → **CPU training is correct**, GPU wouldn't help.
3. **Reward shaping** to get any gradient under sparse demand.
4. **Action index ≠ green phase**: index 1 = yellow (all 12), index 2 = all-red (7/12). A policy that keeps picking 1 or 2 **freezes the signal** → this is the root cause of the deterministic-RL collapse.

### 15 — Testing
Two techniques (APU minimum):
- **Functional / black-box** — 12 test cases TC-01–TC-12, **all PASS**: graph integrity, obs shape/range, action space, TGNN forward pass, MIN_GREEN, episode termination, **seed reproducibility to 4 dp**.
- **Model / performance** — 5 policies × 5 seeds × 600 steps + exact paired permutation test + **3,600-step long-horizon diagnostic**.
No UAT with traffic officers — logged as a limitation and recommended next step.

### 16 — Results: five-policy comparison
| Policy | Avg wait (s) | Throughput | Note |
|---|---|---|---|
| Fixed-time | 329.0 ± 11.2 | 1,038 ± 51 | baseline |
| Random | 209.1 ± 44.8 | 1,049 ± 45 | cycles by luck |
| Max-pressure | 483.5 ± 8.2 | 1,033 ± 52 | pressure signal = noise under sparse demand |
| **RL stochastic** | **225.8 ± 47.1** | **1,132 ± 18** | **−31.4% wait, +9.0% throughput** |
| RL deterministic | 2,320 ± 389 | 1,019 ± 54 | greedy collapse (next slide) |

Throughput gain has the **lowest variance** of any policy → the most robust result. Queue −17.7%, speed ~unchanged.

### 17 — Results: statistics & learning curve
- **Exact paired permutation test (n=5): p = 0.062** on every metric.
- All 5 seeds favour RL on waiting time; 4/5 on throughput.
- With n=5 the **minimum possible p is 1/32 ≈ 0.031** — needs a clean sweep. One dissenting seed → 0.062. **Underpowered, not a null result.** ≥6 seeds would likely reach p<0.05.
- Used permutation not t-test because normality can't be checked at n=5.
- **Learning curve flat** beyond 200k steps (sparse demand → weak gradient) — but **vehicles-served rises 431 → 445 and holds**, so the policy *did* learn to clear traffic.

### 18 — Results: MLP vs TGNN ablation
Same PPO, encoder swapped for a plain MLP: MLP ≈ 2,310 s vs TGNN ≈ 2,400 s vehicle delay (300-step defence run). **3.9% = within single-seed noise → not evidence either way.**
Why: GRU needs multi-step queue patterns; GAT needs platoon propagation — **both need dense demand to activate**, and sparse synthetic demand masks them.
Definitive test (future work): calibrated peak-hour demand, 600+ steps, 5 seeds, same permutation testing.

### 19 — Results: failure-mode analysis (the key finding)
- **rl_det collapse:** greedy argmax freezes on a yellow/all-red index — observation stops changing, argmax keeps picking it → wait runs to 2,320 s. Stochastic escapes by sampling.
- **Long-horizon (3,600 steps ≈ 5 h):** RL clears **964** vehicles vs fixed-time **1,117** (**−13.7%**). Cumulative curves **cross at ~step 720**, just past the training horizon → RL better in-distribution, worse out-of-distribution.
- **Junction 8:** RL gives Approach C only **3.0%** green (fixed-time 47.2%) → permanent stall after ~28 sim-min.
- **Junction 11:** the phase serving one movement selected **0 times in 3,600 steps** → 2 vehicles stuck for the whole run.
- **Root cause (single):** reward has **no minimum-service / phase-coverage constraint** → a locally rational policy abandons low-traffic phases.
- **Found by my own stall detector + phase-history analyser** — the monitoring tooling did its job.

### 20 — Problems & Limitations
Simulation only · synthetic uncalibrated demand (sparse at corridor) · flat learning curve · phase-starvation deadlock (J8/J11) · statistical power (n=5) · centralised policy doesn't zero-shot scale · in-distribution evaluation, no held-out demand, no UAT. Every one has a matching recommendation in the report.

### 21 — Success Criteria — objective achievement
All four **ACHIEVED**, each backed by a file an examiner can open:
- O1 → `road_graph.json` (48/588).
- O2 → `(B, 768)` output, TC-07/08 pass.
- O3 → 500k-step, 12-worker checkpoints.
- O4 → `evaluation.json` (−31.4% wait / +9.0% throughput) + permutation test.
Bonus: monitoring toolchain that surfaced failures the aggregate metrics hide.

### 22 — Future Enhancements (priority order)
1. **MaskablePPO + phase-recency mask** — kills *both* the rl_det collapse and J8/J11 starvation. `action_masks()` stub already in code. ~2–4 weeks.
2. **Calibrate demand to Kathmandu peak-hour counts** — fixes 3 limitations at once (real gradient, conclusive ablation, Kathmandu-relevant numbers).
3. **≥10 evaluation seeds** → statistical significance.
4. **Decentralised MARL** (QMIX / IPPO) → city-scale, zero-shot networks.
5. **Hardware testbed + dashboard usability study** with experts.

### 23 — Conclusion
Delivered a complete, reproducible RL-TSC pipeline on a real OSM Kathmandu corridor. −31.4% wait, +9.0% throughput (600-step, 5 seeds). Four contributions:
- **Technical** — integrated GRU+GAT TGNN + centralised PPO.
- **Systems** — live dashboard + stall detection + phase analyser.
- **Research** — first mechanism-confirmed phase-starvation finding on a real corridor.
- **Regional** — reusable SUMO / graph / route artefacts for Kathmandu (didn't exist publicly before).
Simulation-based; limitations documented; honest failure analysis is the strongest part.

### 24 — Live Demonstration
Switch to the demo. Show: corridor in SUMO; dashboard map with green/amber/red per-junction wait; live phase + countdown; queue/throughput updating every 5 s. Raise demand → queues build, controller re-prioritises longest approach. Toggle adaptive ⇄ fixed-time → waiting-time difference on the metrics view. Point out the stall alert + self-recovery. Time-boxed ~2 min.

### 25 — Thank You / Q&A
Invite questions on design, results, failure analysis, or future work.

---

## Anticipated Q&A (prepare answers)

| Question | Short answer |
|---|---|
| **Why PPO, not DQN?** | Joint action space is `MultiDiscrete([4]×12)` = 4¹² ≈ 17M actions for DQN. PPO handles factored discrete actions natively; SAC is continuous-only. |
| **Your result isn't statistically significant (p=0.062) — so is it real?** | Power issue, not a null. n=5 caps the minimum p at 0.031; needs a 5/5 sweep. All 5 seeds favour RL on wait, effect size is 31%. ≥6 seeds would likely cross 0.05. |
| **The ablation shows TGNN ≈ MLP — was the TGNN worth it?** | Under sparse demand neither the GRU (temporal patterns) nor the GAT (platoon propagation) has situations to exploit. The 3.9% gap is noise. Conclusive test needs dense calibrated demand — that's the #2 recommendation. |
| **What exactly causes J8/J11 starvation, and does MaskablePPO fix it?** | Reward has no phase-coverage term, so the policy concentrates green on high-queue approaches and abandons low-traffic ones (J8: 3% green; J11: 0%). A phase-recency mask forces every phase to be picked within a window → guaranteed minimum service. |
| **Why is deterministic RL so much worse than stochastic?** | Action index 1/2 = yellow/all-red. Greedy argmax can lock onto one; the observation then stops changing so it stays locked → unbounded wait. Sampling escapes. MaskablePPO also fixes this. |
| **Synthetic demand — how much does that limit the conclusions?** | It's the biggest limitation. It weakens the learning gradient and hides the TGNN advantage. The numbers are valid *for this scenario*; calibrated peak-hour demand is needed for Kathmandu-relevant claims. |
| **Is this a real Temporal Graph Network (Rossi et al.)?** | No — and the report is explicit. It's a GRU+GAT discrete-time encoder. Topology is static; only node features evolve. Rossi-style TGN is for graphs where edges appear/disappear. |
| **What would a real deployment need?** | Sensor infrastructure, actuated controllers with external control, a fail-safe reverting to fixed-time, regulatory approval, and calibrated demand. Out of scope for a one-year FYP; listed under future work. |
| **Why centralised, not multi-agent?** | Avoids credit-assignment and non-stationarity; guarantees coordination; clean baseline for isolating the TGNN's contribution. MARL is the scaling path — future work. |
| **Why does max-pressure do so badly?** | It's throughput-optimal only under *saturated* demand. Under sparse demand most lanes have ~0 halting count, so the pressure differential is noise and it freezes on phase 0. Not a fault of the theory — a scenario artefact. |
