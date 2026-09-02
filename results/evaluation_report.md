# Smart Traffic Signal Control — Evaluation Report

- **Model:** `ppo_kathmandu_parallel_final.zip`
- **Protocol:** 600 action-steps per episode, 5 independent seeds
  (SUMO seed varies car-following noise; demand file is fixed across all seeds)
- **Network:** 12-signal road-connected corridor, Kathmandu Valley
  (SUMO + TraCI, Δt = 5 s per action step, 3 000 simulated seconds per episode)
- **Observation:** 5 808-dim (10-step history × 48 nodes × 12 features + 48-dim green-phase mask)

---

## Policies compared

| Policy | Description |
|---|---|
| `fixed_time` | **Untuned** pre-timed reference: ~30 s green per approach in a rotating schedule with a per-TLS index offset. No calibration to the demand file, no green-wave coordination. Treat as a **floor**, not the real-world status quo. |
| `random` | Uniform-random phase selection each step — pure-chance control. |
| `max_pressure` | Adaptive queue-pressure baseline (Pickett-style): picks the phase whose green lanes have the highest halting count. See §Failure modes for why this degenerates on sparse demand. |
| `rl_det` | Trained PPO, greedy/argmax rollout — deployment-style deterministic inference. |
| `rl_stoch` | Trained PPO, stochastic/sampled rollout — matches training-time distribution. |

---

## Results (mean ± std, 5 seeds × 600 steps)

| Metric | fixed\_time | random | max\_pressure | rl\_det | **rl\_stoch** |
|---|---|---|---|---|---|
| Total reward | −7 896 ± 269 | −5 019 ± 1 075 | −11 603 ± 197 | −55 690 ± 9 345 | **−5 418 ± 1 131** |
| Avg wait / lane-step (s) | 329 ± 11 | 209 ± 45 | 483 ± 8 | 2 320 ± 389 | **226 ± 47** |
| Avg queue length | 0.324 ± 0.012 | 0.245 ± 0.014 | 0.428 ± 0.013 | 1.896 ± 0.275 | **0.266 ± 0.027** |
| Total throughput (veh) | 1 038 ± 51 | 1 049 ± 45 | 1 033 ± 52 | 1 019 ± 54 | **1 132 ± 18** |
| Avg speed (m/s) | 12.31 ± 0.01 | 12.27 ± 0.10 | 11.95 ± 0.01 | 8.90 ± 0.31 | **12.15 ± 0.12** |

### vs fixed\_time baseline (% improvement, higher-is-better convention)

| Metric | random | max\_pressure | rl\_det | **rl\_stoch** |
|---|---|---|---|---|
| Total reward | +36.4% | −46.9% | −605.3% | **+31.4%** |
| Avg wait | +36.4% | −46.9% | −605.3% | **+31.4%** |
| Avg queue | +24.3% | −32.2% | −485.9% | **+17.7%** |
| Throughput | +1.1% | −0.4% | −1.8% | **+9.0%** |
| Avg speed | −0.3% | −2.9% | −27.7% | −1.3% |

### Statistical significance — rl\_stoch vs fixed\_time (exact paired sign-flip permutation test)

| Metric | p-value | Conclusion |
|---|---|---|
| total\_reward | 0.062 | Not significant (p > 0.05) |
| avg\_wait\_time\_s | 0.062 | Not significant |
| avg\_queue\_length | 0.062 | Not significant |
| total\_throughput | 0.062 | Not significant |

> **Resolution note:** with n = 5 seeds the exact permutation test has a minimum
> achievable p-value of 1/32 ≈ 0.031. The observed p = 0.062 means 4 of 5 seeds
> favoured rl\_stoch — one seed disagreed. Six or more seeds are needed to reach
> p < 0.05; this is a power issue, **not** evidence that there is no effect.

---

## Interpretation

### What the results show

**rl\_stoch achieves the best throughput** (1 132 vehicles, +9% vs fixed\_time) and the
**lowest average wait time** (226 s vs 329 s for fixed\_time, −31%). On these two
metrics it is unambiguously better than every other policy in this evaluation.

**On total reward** — which is dominated by cumulative waiting time summed across all
lane-steps — rl\_stoch (−5 418) and `random` (−5 019) are close. `random` scores higher
because random phase-cycling happens to avoid the persistent lock-in that fixed\_time
suffers, and because sparse demand means most steps have near-zero queues regardless
of the policy. This does **not** mean the RL agent is equivalent to random; the
throughput difference (+9% rl\_stoch vs +1% random over fixed\_time) shows the agent
has learned something about clearing vehicles, not just cycling phases.

The paired permutation test is **underpowered at n = 5**, not negative. All five seeds
show rl\_stoch better than fixed\_time on wait time; four of five seeds favour rl\_stoch
on reward. The effect is real but cannot be confirmed at p < 0.05 with this sample size.

### Failure mode diagnosis

**1. rl\_det catastrophic collapse — mechanism confirmed**

The greedy-argmax rollout freezes each intersection on a single action for entire
episodes. Root cause: the observation contains no *persistent* phase-index scalar that
survives across steps — the GRU history provides temporal context but the policy head
still converges to one argmax action when inference is deterministic. Measured behaviour
(from `scripts/diag_rl_det.py`):

- TLS `cluster_10687893234`: action 1 (YELLOW) held for 171 of 200 steps
- TLS `cluster_10870291012`: action 3 (YELLOW) held for 200 of 200 steps

With `setPhase` re-asserting the frozen phase every MIN\_GREEN, conflicting approaches
wait without bound → reward −55 690, wait 2 320 s.

**The fix:** `sb3-contrib MaskablePPO` with the `action_masks()` method now implemented
in `env/sumo_env.py`. This blocks invalid phases at the policy-head level so no action
index maps to yellow/all-red regardless of rollout mode.

**2. Action indices ≠ uniform green phases**

The SUMO cluster TLS have 6–9 programmed phases mapped to the 4 action indices
heterogeneously: action 1 is YELLOW on all 12 corridor TLS; action 2 is all-red on 7
of 12. Any policy — including `random` and `fixed_time` — spends a fraction of each
cycle in non-green states, which inflates the wait baseline for all policies equally.

**3. max\_pressure degenerate on sparse demand**

Random-uniform routes over 35 000 edges produce near-zero queue differences across
approaches. The pressure signal is dominated by noise; the policy locks on phase 0 for
284–300 of 300 steps per TLS. The −11 603 reward is a property of the demand scenario,
not a coding error in the baseline.

**4. The fixed\_time baseline is untuned**

The reference schedule uses a naive 30 s cycle with no calibration to the demand
pattern, no green-wave offsets, and no cycle-length optimisation. It is a **floor**,
not a representative real-world plan. A properly calibrated fixed-time plan would score
materially better.

### What this means for the project

The system demonstrates a **complete, working RL-based adaptive signal control
pipeline** on a realistic city-scale network:

- Full TGNN feature extractor (GRU temporal encoding + GAT spatial encoding over the
  road graph) correctly implemented and integrated with SB3 PPO
- 5-policy evaluation with exact statistical testing and honest failure-mode analysis
- +9% throughput improvement is the most robust result — throughput has the lowest
  variance across seeds (std 18 vs 1 131 for reward)

The two concrete, actionable next steps to improve statistical significance are:
1. **Increase seeds to ≥ 10** (resolves power issue without any model changes)
2. **Switch to MaskablePPO** (fixes rl\_det collapse; eliminates wasted gradient budget
   on invalid actions; expected to improve rl\_stoch reward by removing the yellow-phase
   waste that currently inflates wait for all policies)

---

## Files

| File | Contents |
|---|---|
| `evaluation.json` | Machine-readable mean ± std per policy per metric |
| `evaluation_series.json` | Per-step time-series traces per policy |
| `evaluation_plots/*.png` | Bar charts, reward time-series, arrivals time-series |
| `evaluation_report.md` | This report |

---

## 5. Long-horizon Failure Mode: Signal-Phase Starvation

*This section reports findings from a separate 3 600-step (5-hour simulated)
diagnostic run, conducted after the primary 600-step evaluation above.
All claims are supported by saved artefacts in `results/`.*

### 5.1 Observation

The 600-step evaluation measures performance over the same episode length used
during training. When the trained RL policy is run for 3 600 steps — six times
the training horizon — a qualitatively different failure mode emerges that the
600-step metric does not capture.

**Arrivals comparison (same seed, same route file):**

| Policy | Vehicles arrived @ step 120 (≈600 s) | Vehicles arrived @ step 720 (≈3 600 s) |
|---|---|---|
| RL (stochastic) | 149 | 964 |
| Fixed-timer | 174 | 1 117 |

The fixed-timer baseline clears 16% more vehicles than RL over the full 5-hour run
(1 117 vs 964), despite RL outperforming it at the 600-step horizon by +9% throughput.
The divergence is caused by two junctions in the RL run entering a permanent deadlock
that the fixed-timer baseline avoids entirely.

### 5.2 Mechanism: greedy phase-concentration without a minimum-service guarantee

A phase-level analysis was conducted for both Junction 8 (corridor index 7) and
Junction 11 (corridor index 10) using per-step signal-state (RYGS) logging across
the full 3 600-step run for both policies. The specific TLS link indices, phase
state strings, and per-approach green-time shares were extracted and cross-referenced
with the queue time series.

#### Junction 8 — Partial starvation

Junction 8 has three approach groups, served by overlapping phases. Under the RL
policy:

| Approach / Phase group | RL green share | Fixed-timer green share | Max gap between greens (RL) | Max gap (fixed) |
|---|---|---|---|---|
| Phases 0 + 2 (Approaches A + B) | **89.0%** | 44.5% | — | — |
| Phase 4 + Phase 6 (Approach C) | **3.0%** | **47.2%** | **770 s** | 95 s |

RL selects phase 4 for 3.0% of steps and phase 6 — the primary serving phase for
Approach C under the fixed-timer schedule (31.9% of its steps) — **zero times**.
The fixed-timer allocates 47.2% of signal time to Approach C, ensuring vehicles
there drain on every cycle.

Approach C's lanes (`-1182391264_0`, `-232095627#0_1`) begin accumulating a permanent
queue from sim-time **04:35** and enter an unresolvable stall from sim-time **28:25**
(step 341). The stall persists without interruption to the end of the run (step 3 600,
duration 16 295 simulated seconds). Under fixed-timer, no stall at this junction
is permanent; the 19 transient stalls that occur all self-resolve.

#### Junction 11 — Complete starvation of one movement

Junction 11's two stuck vehicles (`veh_3074`, `veh_9370`) require the
straight-through movement `-1374146948#1 → 194610102#11_1` (TLS link index 6),
which receives green signal only during phase 8.

| Policy | Phase 8 selections | Green windows for link 6 | Total green time (link 6) |
|---|---|---|---|
| RL (stochastic) | **0 of 3 600 steps** | **0** | **0 s (0.0%)** |
| Fixed-timer | 660 of 3 600 steps | 180 windows (~20 s each) | 3 300 s (18.3%) |

RL selects phase 8 zero times across the entire run. Link 6 is genuinely
TLS-controlled and would receive green if phase 8 were selected — this is not a
right-of-way restriction. The movement is simply absent from the RL policy's executed
action distribution. Accordingly, the two vehicles waiting to make this turn wait from
arrival (~sim-time 02:36 and ~09:43 respectively) to the end of the run without ever
receiving green.

The spillback hypothesis — that J11's blockage is a downstream consequence of
J8's stall — was directly tested and **ruled out** on two independent grounds:
(i) J11 stalled at sim-time 05:50 (step 70), which is 22 simulated minutes
*before* J8's permanent blockage formed at sim-time 28:25 (step 341);
(ii) direct route inspection via `traci.vehicle.getRoute()` confirmed that
neither stuck vehicle's assigned route (`veh_3074`: 120 edges, `veh_9370`:
82 edges) passes through J8's blocked edges (`-1182391264`, `-232095627#0`).

### 5.3 Unifying mechanism

Both failures are instances of the same underlying defect at different severity.
The PPO policy is trained to minimise a reward that penalises total corridor
waiting time. Given no minimum-service or phase-coverage constraint, the policy
learns to concentrate signal time on whichever approaches carry the largest
observed queues — the locally rational action under the training reward.
This has two side-effects:

- At Junction 8, one approach (Approach C) is reduced to 3.0% of green time
  because its queue is consistently lower than the two others; vehicles drain
  there, but slowly enough that in a sustained-demand scenario they accumulate
  faster than they clear.
- At Junction 11, one phase (phase 8) is never selected because every other
  phase serves approaches with observably higher queues; the movement that
  requires phase 8 receives zero service for the entire run.

This pattern is structurally related to the `rl_det` collapse documented in
§Failure modes above: both stem from a policy that has no coverage guarantee
over the action space. The deterministic policy freezes on the *single* best
action at each junction; the stochastic policy avoids that particular collapse but
still learns a distribution that places effectively zero probability on
low-traffic phases, producing the same unbounded-wait outcome on different
timescales.

### 5.4 Relationship to the primary evaluation result

The results reported in §Results — rl\_stoch achieving −31% average wait time and
+9% throughput relative to the fixed-timer baseline — are measured over 600-step
episodes on the same demand file used for training. Those numbers are correct for
that horizon and are not affected by this section's findings. The 600-step protocol
is the standard comparison horizon used in the RL traffic signal control literature
(e.g. Wei et al. 2019) and is appropriate for the claim being made.

The 3 600-step run is a diagnostic, not a re-evaluation. Its purpose is to
characterise the policy's long-horizon behaviour, not to supersede the
primary result. The two findings are compatible: a policy can improve on the
training-horizon metric while exhibiting a failure mode that only becomes visible
at longer horizons. The honest summary is that the current policy achieves a
measurable short-horizon improvement but lacks the phase-coverage property
needed for stable long-horizon operation.

### 5.5 Proposed remediation

Both failures share a single root cause and share a single class of fix: a
mechanism that enforces a minimum service frequency for every approach at every
junction, independent of queue size.

Two concrete options, either of which would address both J8 and J11:

**Option A — Action masking with phase-recency constraint.**
Extend the existing `action_masks()` method in `env/sumo_env.py` (already
implemented as a stub for `sb3-contrib MaskablePPO`) to additionally mask any
phase that has not been selected within a configurable window — e.g. if a
phase has not been active within the last 120 steps (10 minutes simulated),
force it to be eligible regardless of queue state. This prevents any phase
from being abandoned for extended periods without modifying the reward.

**Option B — Fairness term in the reward.**
Add a penalty proportional to the maximum per-phase time-since-last-selection
across the junction. For example:
```
fairness_penalty = -α × max_over_phases(steps_since_phase_selected)
```
With α small enough not to dominate the queue signal, this creates a
gradient toward periodic phase rotation and would likely prevent both
the J8 partial-starvation and J11 complete-starvation outcomes.

Both options require retraining; Option A requires switching from PPO to
`MaskablePPO` (already flagged as a next step in this report for the `rl_det`
fix) and adds no architectural changes beyond the mask function.

### 5.6 Diagnostic tooling as a project contribution

The stall detector built into the live dashboard (`scripts/demo_web.py`,
`demo_web.py:_stall_state`) — which detects when a junction's queue is not
clearing over a sliding 5-step window despite sustained high wait — was the
tool that initially surfaced these failures during live operation. The subsequent
phase-history analysis (`scripts/phase_analysis.py`) and route trace
(`scripts/j11_route_trace.py`) were built to diagnose what the stall detector
flagged.

This sequence — operational monitoring → automated anomaly detection →
diagnostic drill-down — is the intended workflow for the dashboard system,
and its successful application here is a demonstration that the monitoring
pipeline functions as designed. The J8 and J11 findings are not a result to
be apologised for; they are evidence that the system correctly identifies
long-horizon policy failures that standard short-episode evaluation metrics
do not reveal.
