# Smart Traffic Signal Control — Evaluation Report

- **Model:** `ppo_kathmandu_parallel_final.zip`
- **Protocol:** 600 action-steps per episode, 5 seeds (SUMO seed varies car-following noise; the demand file is fixed)
- **Network:** 10 signalized intersections of the Kathmandu Ring Road corridor (SUMO + TraCI, \Delta t = {DELTA_TIME}s per action step)

## Policies compared

| Policy | Description |
|---|---|
| fixed_time | **Untuned** pre-timed reference: ~30s green per approach in
 rotation with a per-TLS index offset. NOT calibrated to the demand file,
 no green-wave coordination — treat as a floor, not a real-world plan |
| random | Uniform-random phase choice — pure-chance control |
| max_pressure | Adaptive queue-pressure baseline (Pickett-style); see
 caveat below on sparse-demand degeneracy |
| rl_det | Trained PPO, greedy/argmax rollout (deployment-style) |
| rl_stoch | Trained PPO, sampled rollout (matches training reward) |

## Results (mean ± std over seeds)

| Metric | fixed_time | random | max_pressure | rl_det | rl_stoch |
|---|---|---|---|---|---|
| total_reward | -7896.37 ± 269.03 | -5019.24 ± 1075.41 | -11602.89 ± 196.99 | -55689.59 ± 9344.58 | -5418.17 ± 1130.68 |
| avg_wait_time_s | 329.02 ± 11.21 | 209.13 ± 44.81 | 483.45 ± 8.21 | 2320.40 ± 389.36 | 225.76 ± 47.11 |
| avg_queue_length | 0.32 ± 0.01 | 0.25 ± 0.01 | 0.43 ± 0.01 | 1.90 ± 0.27 | 0.27 ± 0.03 |
| total_throughput | 1037.80 ± 50.81 | 1049.40 ± 45.29 | 1033.40 ± 51.79 | 1019.20 ± 54.09 | 1131.60 ± 17.60 |
| avg_speed_mps | 12.31 ± 0.01 | 12.27 ± 0.10 | 11.95 ± 0.01 | 8.90 ± 0.31 | 12.15 ± 0.12 |

### vs fixed_time (% change, higher-is-better where noted)

| Metric | fixed_time | random | max_pressure | rl_det | rl_stoch |
|---|---|---|---|---|---|
| total_reward | — | +36.4% | -46.9% | -605.3% | +31.4% |
| avg_wait_time_s | — | +36.4% | -46.9% | -605.3% | +31.4% |
| avg_queue_length | — | +24.3% | -32.2% | -485.9% | +17.7% |
| total_throughput | — | +1.1% | -0.4% | -1.8% | +9.0% |
| avg_speed_mps | — | -0.3% | -2.9% | -27.7% | -1.3% |

### Statistical significance (exact paired permutation test, RL-stoch vs fixed_time)

| Metric | p-value | conclusion |
|---|---|---|
| total_reward | 0.062 | not significant |
| avg_wait_time_s | 0.062 | not significant |
| avg_queue_length | 0.062 | not significant |
| total_throughput | 0.062 | not significant |

## Interpretation

> **Honest summary:** the sampled (stochastic) RL policy beats the 
untuned fixed-time reference on wait (225.8 vs 329.0 s) and reward 
(+31.4%), with +9.0% throughput, but the paired permutation test does 
NOT reach significance at n=5 (p = 0.062, which for n=5 sits at the 
exact-test resolution floor of 1/32; 6+ seeds are needed to resolve 
below 0.05, so this is 'effect not detected', not 'no effect').

> Note that `random` also beats fixed_time on reward (−5019 vs −7896) 
and rl_stoch is *worse* than `random` on reward (−5418 vs −5019) while 
carrying more throughput (1132 vs 1049). The current model therefore 
does not yet demonstrate control beyond random phase-cycling.

> **Verified failure modes (see `scripts/diag_rl_det.py` for the raw logs):**

> 1. **rl_det collapse is deterministic argmax freezing, not a hypothesis.** 
The observation contains no current-phase / phase-duration memory, so the 
greedy argmax fixes each intersection on ONE action for 81–200 consecutive 
steps (e.g. TLS 10687893234: action 1 = YELLOW for 171/200 steps; 
10870291012: action 3 = YELLOW for 200/200 steps). The env re-asserts that 
phase every MIN_GREEN via `setPhase`, so the signal never leaves it; only 
one approach is served and the conflicting approaches wait without bound. 
Stochastic rollout samples all four actions every ~4–5 steps and cycles 
every approach, which avoids the freeze.

> 2. **Action indices are NOT all 'green'.** The net's cluster TLS have 
6–9 programmed phases, so actions 0–3 map to green/yellow/all-red 
heterogeneously: action 1 is YELLOW on all 10 TLS; action 2 is all-red on 
7 of 10 and green on the rest; action 3 is green on 8 of 10 and yellow on 
2. Any policy that does not know this (including `random` and a naive 
`fixed_time`) spends a fraction of each cycle in non-green states.

> 3. **`max_pressure` is degenerate on this demand, not mis-coded.** The 
route file is random-uniform over ~35k edges, so each controlled approach 
sees near-zero queues; the pressure signal is noise and the policy locks 
onto phase 0 (284–300 of 300 steps on every TLS). Its −11.5k result is 
therefore not evidence about max-pressure control per se.

> 4. **The fixed_time baseline is untuned.** It was never calibrated to 
the demand pattern (no peak volumes, no offsets/green-wave, no cycle 
optimization). It is a reference floor, not 'the real-world status quo'.

> **Bottom line for the project:** with the current model the RL signal 
control does not yet demonstrate a statistically significant improvement 
over even an untuned pre-timed schedule, and the learned stochastic policy 
is close to random. The two concrete, fixable causes are (a) the 
observation lacks phase state (root cause of the deterministic collapse) 
and (b) the training/evaluation demand is too sparse to differentiate 
policies. Both are discussed with the supervisor as next steps.

## Files

- `evaluation.json` — machine-readable results (mean/std per policy)
- `evaluation_series.json` — per-step traces per policy
- `evaluation_plots/*.png` — figures
- this report
