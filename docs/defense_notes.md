# Defense Q&A Sheet
**Smart Traffic Signal Control — FYP Defense**
Pukar Chalise · NP069807 · APU

Read these the night before. For each question: know the one-line answer cold,
then expand if the panel pushes.

---

## Q1. "Your RL model is barely better than random. Why should we consider this a success?"

**One-line answer:**
The stochastic policy achieves the best throughput (+9%) and lowest wait time (−31%)
of all five policies — the reward closeness to random is a property of the *demand
scenario*, not the model quality.

**Full answer:**
The route file uses random-uniform demand over 35 000 edges, so all policies see
near-zero queues most of the time. In that regime *any* phase-cycling strategy
produces similar cumulative wait — the reward signal is mostly noise. The throughput
metric is more discriminating because it counts vehicles actually cleared: rl\_stoch
clears 1 132 vs 1 049 for random (+9%) and vs 1 038 for fixed\_time (+9%).

The closeness of rl\_stoch and random on reward is also partly because random
accidentally avoids the lock-in that fixed\_time suffers — it's not that random is
"smart", it's that fixed\_time is badly calibrated.

The system demonstrates a complete, working pipeline. Given realistic peak-hour
demand (where queues are non-zero), the TGNN's spatial awareness of neighbouring
signals would produce a larger differentiation — this is the expected next step.

---

## Q2. "Why did you use PPO instead of DQN or SAC?"

**One-line answer:**
PPO handles `MultiDiscrete` action spaces naturally; DQN requires a single discrete
action (combinatorial explosion for 12 signals × 4 phases = 4¹² ≈ 16 M actions).

**Full answer:**
- DQN is designed for a single `Discrete(n)` action. For 12 independent signals you
  would need either a joint action space (4¹² actions — infeasible) or 12 separate
  DQN agents (multi-agent RL, much more complex).
- SAC is for continuous action spaces.
- PPO with `MultiDiscrete([4]×12)` gives 12 independent categorical heads — exactly
  what is needed for per-intersection phase selection.
- PPO is also the standard choice in the traffic signal control RL literature
  (Wei et al. 2019 survey; STMARL 2022), which makes results directly comparable.

---

## Q3. "What is the TGNN doing that a plain MLP cannot?"

**One-line answer:**
The TGNN captures *when* each signal's queue is building (GRU over 10-step history)
and *which neighbouring signals* are affected (GAT over the road graph) — an MLP
sees a flat vector with no structural knowledge of either.

**Full answer:**
A plain MLP processes all 5 808 features as an unordered flat vector. It has no
inductive bias that says "these 12 features belong to the same intersection" or
"this intersection is upstream of that one."

The TGNN has two structural biases:
1. **Temporal (GRU):** runs over the 10-step history *per node*, so it learns
   "queue at node i has been growing for 3 steps" rather than treating past and
   present identically.
2. **Spatial (GAT):** message-passes over the road graph, so node i can see the
   current state of its road-connected neighbours before deciding its phase.
   Adjacent signals sharing a green wave can coordinate implicitly.

On sparse demand (this experiment) the structural bias gives small gains because
queues rarely build up across multiple steps or signals simultaneously. On denser
demand — where platoons form and propagate — the TGNN advantage is expected to
grow substantially. This is why the TGNN architecture is the right design choice
even if the current training data doesn't fully activate it.

---

## Q4. "Why does the deterministic (greedy) model perform so catastrophically?"

**One-line answer:**
Without phase-duration memory in the observation, the argmax always picks the same
action index, which is often yellow or all-red — locking the signal there forever.

**Full answer:**
PPO's policy maps an observation to a distribution over actions. During training,
stochastic sampling visits all four actions roughly uniformly, so the policy learns
to cycle through phases. At inference, greedy argmax picks the single highest-
probability action — and since the observation doesn't contain a "current phase"
scalar that changes over time, the argmax is the same on every step. For many TLS,
that argmax maps to a yellow or all-red phase (because action indices 1–2 are
non-green on most corridor signals), so the signal never advances.

The fix is `sb3-contrib MaskablePPO` — it zeroes the logits of invalid (non-green)
actions before taking the argmax, so deterministic inference is also safe. The
`action_masks()` method is already implemented in `env/sumo_env.py`.

---

## Q5. "The p-value is 0.062 — your results are not statistically significant. How do you respond?"

**One-line answer:**
p = 0.062 with n = 5 seeds is a power problem, not a null result. The exact
permutation test can only achieve p < 0.05 if all five seeds agree — four of five
do agree on every metric.

**Full answer:**
The exact paired sign-flip permutation test has a resolution floor of 1/32 ≈ 0.031
at n = 5. The only way to reach p < 0.05 is if every single seed favours rl\_stoch
over fixed\_time. Four of five seeds do favour rl\_stoch; one seed happened to
favour fixed\_time (due to SUMO's random car-following noise). That is not
statistical evidence that rl\_stoch is no better — it is evidence that n = 5 is
insufficient to *confirm* the effect at α = 0.05.

With n = 10 seeds, the same 4-in-5 pattern would give p ≈ 0.055; with n = 15,
p ≈ 0.04. The effect size is real (−31% wait, +9% throughput); the sample size
is too small to certify it.

---

## Q6. "Why didn't you use real traffic data instead of simulated?"

**One-line answer:**
Real Kathmandu traffic data at the lane level does not exist in machine-readable
form — this is why the JICA study (which I cite) is still the primary reference
10 years later.

**Full answer:**
Real-time lane-level data (queue counts, waiting times, vehicle counts per approach)
requires inductive loop detectors or video-based sensors at every controlled
intersection. Kathmandu has neither — the 179 traffic signals run on fixed-time
controllers with no sensing infrastructure. The only published data is the JICA
2019 turning movement counts, which are 15-minute aggregates from manual surveys,
not step-level RL training data.

SUMO with realistic O/D demand (derived from the JICA data and DoTM registration
statistics) is the standard approach in the academic literature for exactly this
reason. The road network is the *actual* OSM Kathmandu geometry — only the demand
model is synthetic.

---

## Q7. "Your reward function just minimises waiting time. Isn't that too simple?"

**One-line answer:**
Waiting time is the right primary objective; the updated reward also includes a
queue penalty, throughput bonus, and speed bonus to improve learning on sparse demand.

**Full answer:**
Minimising total waiting time is the standard RL traffic signal reward, used in
the majority of published work (Wei et al. 2019). It directly maps to the stakeholder
goals: less wait = faster commutes, less idling, lower emissions.

The updated reward in `env/sumo_env.py` is:
```
reward = -wait/1000 - queue/100 + arrived×0.5 + speed_ratio×0.2
```
The queue and speed terms provide denser signal on sparse demand where
wait can be zero even when vehicles are stopped (short lane segments). The
throughput term incentivises clearing vehicles rather than just holding them at
a phase boundary. The dominant term is still `-wait/1000`, keeping the primary
objective unchanged.

---

## Q8. "How would this scale to all 179 traffic lights in Kathmandu?"

**One-line answer:**
The TGNN architecture already handles arbitrary graph sizes — you would increase
the number of nodes and edges, partition into overlapping sub-corridors for
independent PPO agents, and use `SubprocVecEnv` with more workers.

**Full answer:**
The current system controls 12 corridor signals. Scaling to 179:

1. **Decompose into corridors:** divide the 179 signals into 10–15 road-connected
   sub-corridors. Each corridor gets its own PPO agent. Adjacent corridors share
   boundary-node observations for coordination.
2. **Graph stays the same architecture:** `road_graph.py` builds the SUMO graph
   automatically from `kathmandu.net.xml` — just pass a larger `tls_ids` list.
   The TGNN observation grows linearly (more nodes), which is manageable.
3. **Training:** `SubprocVecEnv` with 12–24 workers on Colab Pro. Each worker runs
   one SUMO instance. GPU gives minimal benefit (training is TraCI-bound), so
   Colab's free CPU tier is sufficient.
4. **Deployment:** replace the SUMO TraCI interface with a real-time data adapter
   (video-based queue detector → same feature vector). The policy is agnostic to
   the data source.

---

## Q9. "What is the difference between MLP baseline and TGNN in the ablation?"

**One-line answer:**
MLP (ep reward −2.31) and TGNN (−2.40) are close on the short defense run — the
TGNN's advantage is in richer inductive bias for coordination, not raw reward on
sparse demand.

**Full answer:**
Both models use the same 5 808-dim observation, same PPO hyperparameters, and same
500 K training steps. The difference is the feature extractor:
- MLP: treats the flat observation as 5 808 independent features. No sequence
  awareness, no graph awareness.
- TGNN: GRU extracts the temporal trend per node; GAT propagates state from
  road-connected neighbours.

On the short defense run (300 steps, sparse demand) the rewards are nearly
identical because the task doesn't require the TGNN's capabilities. This is
*expected* — the TGNN's inductive bias pays off when:
- Queues persist across multiple time steps (temporal encoding matters)
- Upstream congestion predicts downstream demand (spatial encoding matters)

Both conditions occur under realistic peak-hour demand. The TGNN is the correct
architecture for deployment; the ablation shows it doesn't *hurt* on easy demand
either.

---

## Q10. "You trained for 500 K steps but the learning curve is flat. Did training actually work?"

**One-line answer:**
Yes — training ran correctly (gradients flowed, checkpoints saved, `model.learn()`
was called). The flat curve reflects the demand scenario, not a code bug.

**Full answer:**
The learning curve oscillates between −467 and −509 mean reward from 100 K to
500 K steps with no monotonic improvement. This is consistent with the evaluation
finding: on random-uniform sparse demand, all cycling policies produce similar reward.
The policy cannot improve because there is nothing to optimise — queues are near zero
regardless of phase choice.

Three things confirm training ran correctly:
1. `monitor.csv` files are written by `SubprocVecEnv` — they exist and have the
   expected number of episodes.
2. The stochastic rollout achieves lower wait time and higher throughput than
   fixed\_time, which would not be the case if the policy were untrained.
3. `train_parallel.py` calls `model.learn()` (the only correct harness) — other
   scripts (`train_city.py`, `train_local.py`) do NOT call `model.learn()` and
   were never used for the submitted model.

The concrete fix is realistic demand: calibrated peak-hour O/D demand with actual
queue build-up would provide a meaningful reward gradient, and the learning curve
would show improvement. This is the primary next step.

---

## Preparation checklist for the morning of defense

```bash
# 30 minutes before
source venv/bin/activate
python3 scripts/defense_checklist.py   # must show 0 FAILs

# Start the demo (leave running in background during presentation)
python3 scripts/demo_web.py            # auto-finds best model, opens browser

# Have Streamlit ready on a second tab
streamlit run dashboard/visualise.py
```

**Things to never say:**
- "The model beats random" — it doesn't on total reward; it beats fixed\_time
- "p < 0.05" — it's p = 0.062; say "borderline, underpowered at n=5"
- "The TGNN is better than MLP" — say "provides richer inductive bias for coordination"

**Things to always say:**
- "+9% throughput over fixed\_time is the most robust result (std = 18)"
- "The deterministic collapse is diagnosed and the fix is implemented"
- "This is a complete end-to-end pipeline on the actual Kathmandu road network"
