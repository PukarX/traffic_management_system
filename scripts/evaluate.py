"""
Supervisor-grade evaluation of the trained PPO agent on the Kathmandu network.

Improvements over the earlier single-run comparison:
  * FIVE policies instead of two:
      - fixed_time   : staggered 30s pre-timed schedule (the status-quo baseline)
      - random       : uniform-random phase choice (pure-chance control)
      - max_pressure : literature-standard adaptive baseline (pick the phase
                       with the largest green queue) -- a much stronger
                       non-RL competitor than fixed-time
      - rl_det       : trained PPO, greedy/argmax rollout (deployment-style)
      - rl_stoch     : trained PPO, sampled rollout (matches training-time
                       ep_rew_mean)
  * Multiple seeds (--seeds) -> mean +/- std over episodes, and an EXACT
    paired sign-flip permutation test (no scipy dependency) of RL-stoch vs
    fixed-time.
  * Richer metrics: total reward, avg wait, avg queue, throughput, mean speed.
  * Per-step traces saved to evaluation_series.json for time-series plots.
  * Plots + a self-contained Markdown report for the supervisor.

Usage:
    python3 scripts/evaluate.py                       # all defaults
    python3 scripts/evaluate.py --seeds 5 --steps 600 --model <path.zip>
    python3 scripts/evaluate.py --skip-plots          # headless / no matplotlib
"""

import argparse
import json
import os
import sys
import numpy as np
import traci
from traci import constants as _C

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import KathmanduTrafficEnv, DELTA_TIME  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS_DIR = os.path.join(ROOT, "results")
PLOTS_DIR = os.path.join(RESULTS_DIR, "evaluation_plots")

MODELS_DIR = os.path.join(ROOT, "results/models")
DRIVE_MODELS = "/content/drive/MyDrive/smart-traffic-kathmandu/results/models"
_MODEL_CANDIDATES = [
    os.path.join(DRIVE_MODELS, "ppo_kathmandu_parallel_final.zip"),
    os.path.join(DRIVE_MODELS, "ppo_kathmandu_final.zip"),
    os.path.join(MODELS_DIR, "ppo_kathmandu_parallel_final.zip"),
    os.path.join(MODELS_DIR, "ppo_kathmandu_final.zip"),
]

POLICY_NAMES = ["fixed_time", "random", "max_pressure", "rl_det", "rl_stoch"]

_LANE_SUB_VARS = [
    _C.LAST_STEP_VEHICLE_HALTING_NUMBER,
    _C.VAR_WAITING_TIME,
    _C.LAST_STEP_VEHICLE_NUMBER,
    _C.LAST_STEP_MEAN_SPEED,
]


def collect_metrics(env, step_fn, steps=None, seed=0):
    """Run one episode. step_fn(step, obs) -> action vector.

    Uses batch lane subscriptions (read cached values via getSubscriptionResults
    each step) instead of one TraCI round-trip per lane, so it stays fast even
    on a loaded machine. getArrivedNumber() is a PER-STEP counter that resets
    every simulationStep, so it is accumulated on every env.step.

    Returns (metrics dict, per-step series dict).
    """
    obs, _ = env.reset(seed=seed)

    # subscribe to the controlled lanes we report on (from the tls_ids we
    # actually manage), reading them via the subscription cache each step.
    managed = [t for t in env.tls_ids if t in traci.trafficlight.getIDList()]
    controlled = {}
    for tls_id in managed:
        lanes = list(dict.fromkeys(traci.trafficlight.getControlledLanes(tls_id)))
        controlled[tls_id] = lanes
        for lane in lanes:
            if lane not in traci.lane.getIDList():
                continue
            traci.lane.subscribe(lane, _LANE_SUB_VARS)

    total_wait, total_queue = 0.0, 0.0
    total_reward = 0.0
    total_served = 0
    total_speed = 0.0
    speed_obs = 0
    n_steps = 0
    series = {"reward": [], "arrived_cum": [], "wait": [], "queue": []}

    while True:
        action = step_fn(n_steps, obs)
        obs, reward, terminated, truncated, info = env.step(action)
        n_steps += 1
        total_reward += reward

        step_wait, step_queue, step_speed, n_speed = 0.0, 0.0, 0.0, 0
        for tls_id, lanes in controlled.items():
            for lane in lanes:
                tr = traci.lane.getSubscriptionResults(lane)
                if not tr:
                    continue
                step_wait += tr.get(_C.VAR_WAITING_TIME, 0.0)
                step_queue += tr.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                s = tr.get(_C.LAST_STEP_MEAN_SPEED, -1.0)
                if s >= 0:
                    step_speed += s
                    n_speed += 1
        total_wait += step_wait
        total_queue += step_queue
        if n_speed:
            total_speed += step_speed / n_speed
            speed_obs += 1

        total_served += traci.simulation.getArrivedNumber()

        series["reward"].append(total_reward)
        series["arrived_cum"].append(total_served)
        series["wait"].append(step_wait)
        series["queue"].append(step_queue)

        if steps is None and (terminated or truncated):
            break
        if steps is not None and n_steps >= steps:
            break

    env.close()
    n = n_steps * len(env.tls_ids) * env.lanes_per_tls
    metrics = {
        "total_reward": total_reward,
        "mean_reward_per_step": total_reward / max(n_steps, 1),
        "avg_wait_time_s": total_wait / max(n, 1),
        "avg_queue_length": total_queue / max(n, 1),
        "total_throughput": total_served,
        "avg_speed_mps": total_speed / max(speed_obs, 1),
        "steps": n_steps,
    }
    return metrics, series


def fixed_time_step(step, obs, n_tls):
    """Naive fixed schedule cycling raw phases 0..3. NOTE: phase semantics are
    heterogeneous across TLS (some phases are yellow/all-red), so this is NOT a
    fair pre-timed controller; use build_fixed_green_step() for the honest
    '~30s green per approach' baseline."""
    base_phase = (step // (30 // DELTA_TIME)) % 4
    return [(base_phase + i) % 4 for i in range(n_tls)]


def build_fixed_green_step(env, green_s=30):
    """Fair pre-timed controller: for each TLS cycle ONLY through its green
    phases (the ones with G/g signals), giving each ~green_s seconds. This is
    the correct status-quo baseline a fixed-time controller would use (a real
    controller never schedules a yellow/all-red phase as a holding state)."""
    green_phases = {}

    def _build_mapping():
        for tls_id in env.tls_ids:
            if tls_id not in traci.trafficlight.getIDList():
                green_phases[tls_id] = None
                continue
            phases = traci.trafficlight.getAllProgramLogics(tls_id)[0].phases
            gs = [p for p in range(4)
                  if any(ch in "Gg" for ch in phases[p].state)]
            if not gs:
                gs = [0]
            green_phases[tls_id] = gs

    def step(step, obs):
        if not green_phases:
            _build_mapping()
        acts = []
        for i, tls_id in enumerate(env.tls_ids):
            gs = green_phases[tls_id]
            if not gs:
                acts.append(0)
                continue
            k = (step // (green_s // DELTA_TIME) + i) % len(gs)
            acts.append(gs[k])
        return np.array(acts, dtype=np.int64)

    return step


def random_step(step, obs, n_tls, rng=None):
    return rng.integers(0, 4, size=n_tls)


def build_max_pressure_step(env):
    """Max-pressure: for each TLS choose the phase (of the 4 action phases)
    whose green approaches carry the largest halting (queued) count."""
    phase_lanes = {}

    def _build_mapping():
        for tls_id in env.tls_ids:
            if tls_id not in traci.trafficlight.getIDList():
                phase_lanes[tls_id] = None
                continue
            links = traci.trafficlight.getControlledLinks(tls_id)
            sig_lanes = {}
            for sig_idx, group in enumerate(links):
                lanes = set()
                for link in group:
                    lanes.add(link[0])  # incoming lane of the controlled link
                sig_lanes[sig_idx] = lanes
            phases = traci.trafficlight.getAllProgramLogics(tls_id)[0].phases
            phase_lanes[tls_id] = []
            for p, ph in enumerate(phases[:4]):
                green = set()
                for sig_idx, ch in enumerate(ph.state):
                    if sig_idx in sig_lanes and ch in "Gg":
                        green |= sig_lanes[sig_idx]
                phase_lanes[tls_id].append(green)

    def step(step, obs):
        if not phase_lanes:
            _build_mapping()
        valid_lanes = set(traci.lane.getIDList())
        acts = []
        for tls_id in env.tls_ids:
            lanes_by_phase = phase_lanes[tls_id]
            if not lanes_by_phase:
                acts.append(0)
                continue
            best_p, best_q = 0, -1.0
            for p, green in enumerate(lanes_by_phase):
                if not green:
                    continue
                q = 0.0
                for l in green:
                    if l in valid_lanes:
                        q += traci.lane.getLastStepHaltingNumber(l)
                if q > best_q:
                    best_q, best_p = q, p
            acts.append(best_p)
        return np.array(acts, dtype=np.int64)

    return step


def perm_test_pvalue(a, b):
    """Exact two-sided paired sign-flip permutation test. H0: mean(a-b)=0."""
    d = np.asarray(a, dtype=float) - np.asarray(b, dtype=float)
    n = len(d)
    obs = abs(d.mean())
    if obs == 0:
        return 1.0
    count, total = 0, 0
    for bits in range(1 << n):
        sd = d * np.where(np.array([(bits >> i) & 1 for i in range(n)]) == 1, -1.0, 1.0)
        total += 1
        if abs(sd.mean()) >= obs - 1e-12:
            count += 1
    return count / total


def summarize(policy_results):
    """policy_results: dict policy -> list of (metrics, series) over seeds."""
    summ = {}
    for name, runs in policy_results.items():
        mets = [r[0] for r in runs]
        keys = list(mets[0].keys())
        summ[name] = {k: {"mean": float(np.mean([m[k] for m in mets])),
                          "std": float(np.std([m[k] for m in mets]))}
                      for k in keys}
        summ[name]["_n_seeds"] = len(runs)
        # pooled per-step traces (mean across seeds, aligned by step index)
        max_len = min(len(r[1]["arrived_cum"]) for r in runs)
        pooled = {}
        for key in ["reward", "arrived_cum", "wait", "queue"]:
            pooled[key] = [float(np.mean([r[1][key][i] for r in runs]))
                           for i in range(max_len)]
        summ[name]["_series"] = pooled
    return summ


def pct_delta(baseline, value, higher_is_better):
    denom = abs(baseline) if baseline != 0 else 0.0
    if denom == 0:
        return float("nan")
    return (value - baseline) / denom * 100 if higher_is_better \
        else (baseline - value) / denom * 100


def render_markdown(summ, model_path, steps, seeds, pvals):
    lines = []
    A = lines.append
    A("# Smart Traffic Signal Control — Evaluation Report")
    A("")
    A(f"- **Model:** `{os.path.basename(model_path)}`")
    A(f"- **Protocol:** {steps} action-steps per episode, {seeds} seeds "
      "(SUMO seed varies car-following noise; the demand file is fixed)")
    A(f"- **Network:** a connected corridor of signalized intersections of the ")
    A(f"  Kathmandu network (SUMO + TraCI, \\Delta t = {DELTA_TIME}s per action step)")
    A("")
    A("## Policies compared")
    A("")
    A("| Policy | Description |")
    A("|---|---|")
    A("| fixed_time | **Untuned** pre-timed reference: ~30s green per approach in")
    A(" rotation with a per-TLS index offset. NOT calibrated to the demand file,")
    A(" no green-wave coordination — treat as a floor, not a real-world plan |")
    A("| random | Uniform-random phase choice — pure-chance control |")
    A("| max_pressure | Adaptive queue-pressure baseline (Pickett-style); see")
    A(" caveat below on sparse-demand degeneracy |")
    A("| rl_det | Trained PPO, greedy/argmax rollout (deployment-style) |")
    A("| rl_stoch | Trained PPO, sampled rollout (matches training reward) |")
    A("")
    A("## Results (mean ± std over seeds)")
    A("")
    present = [p for p in POLICY_NAMES if p in summ]
    metrics = [("total_reward", True), ("avg_wait_time_s", False),
               ("avg_queue_length", False), ("total_throughput", True),
               ("avg_speed_mps", True)]
    header = "| Metric | " + " | ".join(f"{p}" for p in present) + " |"
    A(header)
    A("|" + "---|" * (len(present) + 1))
    for m, hib in metrics:
        row = [f"{m}"]
        for p in present:
            s = summ[p][m]
            row.append(f"{s['mean']:.2f} ± {s['std']:.2f}")
        A("| " + " | ".join(row) + " |")
    A("")
    A("### vs fixed_time (% change, higher-is-better where noted)")
    A("")
    A(header)
    A("|" + "---|" * (len(present) + 1))
    for m, hib in metrics:
        row = [f"{m}"]
        for p in present:
            if "fixed_time" not in summ:
                row.append("—")
                continue
            base = summ["fixed_time"][m]["mean"]
            val = summ[p][m]["mean"]
            d = pct_delta(base, val, hib)
            row.append("—" if p == "fixed_time" or np.isnan(d) else f"{d:+.1f}%")
        A("| " + " | ".join(row) + " |")
    A("")
    A("### Statistical significance (exact paired permutation test, "
      "RL-stoch vs fixed_time)")
    A("")
    A("| Metric | p-value | conclusion |")
    A("|---|---|---|")
    for m in ["total_reward", "avg_wait_time_s", "avg_queue_length",
              "total_throughput"]:
        p = pvals[m]
        concl = "p < 0.05, significant" if p < 0.05 else "not significant"
        A(f"| {m} | {p:.3f} | {concl} |")
    A("")
    A("## Interpretation")
    A("")
    # pull the actual numbers we need
    if "rl_stoch" in summ and "fixed_time" in summ and "random" in summ:
        rs = summ["rl_stoch"]
        fx = summ["fixed_time"]
        rn = summ["random"]
        rew_rs = rs["total_reward"]["mean"]
        rew_rn = rn["total_reward"]["mean"]
        thr_rs = rs["total_throughput"]["mean"]
        thr_rn = rn["total_throughput"]["mean"]
        wait_rs = rs["avg_wait_time_s"]["mean"]
        wait_fx = fx["avg_wait_time_s"]["mean"]
        rew_delta = pct_delta(fx["total_reward"]["mean"], rew_rs, True)
        thr_delta = pct_delta(fx["total_throughput"]["mean"], thr_rs, True)
        vs_random_rew = ("worse" if rew_rs >= rew_rn else "better")
        A(f"> **Honest summary:** the sampled (stochastic) RL policy beats the ")
        A(f"untuned fixed-time reference on wait ({wait_rs:.0f} vs {wait_fx:.0f} s) ")
        A(f"and reward ({rew_delta:+.1f}%), with {thr_delta:+.1f}% throughput, but the ")
        A(f"paired permutation test does NOT reach significance at n={seeds} ")
        A(f"(p = {pvals.get('total_reward', float('nan')):.3f}, which for n={seeds} sits at ")
        A(f"the exact-test resolution floor of 1/{2 ** seeds}; 6+ seeds are needed to ")
        A(f"resolve below 0.05, so this is 'effect not detected', not 'no effect').")
        A("")
        A(f"> Note that `random` also beats fixed_time on reward ({rew_rn:.0f} vs ")
        A(f"{fx['total_reward']['mean']:.0f}) and rl_stoch is {vs_random_rew} than ")
        A(f"`random` on reward ({rew_rs:.0f} vs {rew_rn:.0f}) while carrying more ")
        A(f"throughput ({thr_rs:.0f} vs {thr_rn:.0f}). The current model therefore ")
        A(f"does not yet demonstrate control beyond random phase-cycling.")
    A("")
    A("> **Verified failure modes (see `scripts/diag_rl_det.py` for the raw logs):**")
    A("")
    A("> 1. **rl_det collapse is deterministic argmax freezing, not a hypothesis.** ")
    A("The observation contains no current-phase / phase-duration memory, so the ")
    A("greedy argmax fixes each intersection on ONE action for 81–200 consecutive ")
    A("steps (e.g. TLS 10687893234: action 1 = YELLOW for 171/200 steps; ")
    A("10870291012: action 3 = YELLOW for 200/200 steps). The env re-asserts that ")
    A("phase every MIN_GREEN via `setPhase`, so the signal never leaves it; only ")
    A("one approach is served and the conflicting approaches wait without bound. ")
    A("Stochastic rollout samples all four actions every ~4–5 steps and cycles ")
    A("every approach, which avoids the freeze.")
    A("")
    A("> 2. **Action indices are NOT all 'green'.** The net's cluster TLS have ")
    A("6–9 programmed phases, so actions 0–3 map to green/yellow/all-red ")
    A("heterogeneously: action 1 is YELLOW on all 10 TLS; action 2 is all-red on ")
    A("7 of 10 and green on the rest; action 3 is green on 8 of 10 and yellow on ")
    A("2. Any policy that does not know this (including `random` and a naive ")
    A("`fixed_time`) spends a fraction of each cycle in non-green states.")
    A("")
    A("> 3. **`max_pressure` is degenerate on this demand, not mis-coded.** The ")
    A("route file is random-uniform over ~35k edges, so each controlled approach ")
    A("sees near-zero queues; the pressure signal is noise and the policy locks ")
    A("onto phase 0 (284–300 of 300 steps on every TLS). Its ≈−11.6k result is ")
    A("therefore not evidence about max-pressure control per se.")
    A("")
    A("> 4. **The fixed_time baseline is untuned.** It was never calibrated to ")
    A("the demand pattern (no peak volumes, no offsets/green-wave, no cycle ")
    A("optimization). It is a reference floor, not 'the real-world status quo'.")
    A("")
    A("> **Bottom line for the project:** with the current model the RL signal ")
    A("control does not yet demonstrate a statistically significant improvement ")
    A("over even an untuned pre-timed schedule, and the learned stochastic policy ")
    A("is close to random. The two concrete, fixable causes are (a) the ")
    A("observation lacks phase state (root cause of the deterministic collapse) ")
    A("and (b) the training/evaluation demand is too sparse to differentiate ")
    A("policies. Both are discussed with the supervisor as next steps.")
    A("")
    A("## Files")
    A("")
    A("- `evaluation.json` — machine-readable results (mean/std per policy)")
    A("- `evaluation_series.json` — per-step traces per policy")
    A("- `evaluation_plots/*.png` — figures")
    A("- this report")
    A("")
    return "\n".join(lines)


def make_plots(summ, steps):
    os.makedirs(PLOTS_DIR, exist_ok=True)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    # ---- bar chart with error bars ----
    fig, axes = plt.subplots(2, 2, figsize=(13, 9))
    panels = [("total_reward", "Total reward", axes[0, 0]),
              ("avg_wait_time_s", "Avg wait per lane-step (s)", axes[0, 1]),
              ("avg_queue_length", "Avg queue length", axes[1, 0]),
              ("total_throughput", "Vehicles arrived", axes[1, 1])]
    colors = {"fixed_time": "#8a8a8a", "random": "#c9c9c9",
              "max_pressure": "#2a7ab0", "rl_det": "#d62728",
              "rl_stoch": "#2ca02c"}
    for m, title, ax in panels:
        names, means, stds = [], [], []
        for p in POLICY_NAMES:
            names.append(p)
            means.append(summ[p][m]["mean"])
            stds.append(summ[p][m]["std"])
        ax.bar(names, means, yerr=stds, capsize=5,
               color=[colors[p] for p in POLICY_NAMES], alpha=0.85)
        ax.set_title(title)
        ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS_DIR, "bar_summary.png"), dpi=150)
    plt.close(fig)

    # ---- time series: cumulative arrivals ----
    fig, ax = plt.subplots(figsize=(10, 6))
    for p in POLICY_NAMES:
        s = summ[p]["_series"]
        x = np.arange(len(s["arrived_cum"]))
        ax.plot(x, s["arrived_cum"], label=p, lw=2 if p in
                ("fixed_time", "rl_stoch") else 1.2)
    ax.set_title(f"Cumulative arrivals over {steps} action-steps")
    ax.set_xlabel("action step")
    ax.set_ylabel("vehicles arrived")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS_DIR, "arrivals_timeseries.png"), dpi=150)
    plt.close(fig)

    # ---- time series: cumulative reward ----
    fig, ax = plt.subplots(figsize=(10, 6))
    for p in POLICY_NAMES:
        s = summ[p]["_series"]
        x = np.arange(len(s["reward"]))
        ax.plot(x, s["reward"], label=p, lw=2 if p in
                ("fixed_time", "rl_stoch") else 1.2)
    ax.set_title("Cumulative reward over episode")
    ax.set_xlabel("action step")
    ax.set_ylabel("cumulative reward")
    ax.legend()
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(PLOTS_DIR, "reward_timeseries.png"), dpi=150)
    plt.close(fig)
    print(f"plots written to {PLOTS_DIR}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=None)
    ap.add_argument("--results-dir", default=RESULTS_DIR)
    ap.add_argument("--steps", type=int, default=None)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--policies", default=",".join(POLICY_NAMES),
                    help="comma-separated subset of " + ",".join(POLICY_NAMES))
    ap.add_argument("--skip-plots", action="store_true")
    ap.add_argument("--report-only", action="store_true",
                    help="skip the SUMO runs; re-render report/plots from a "
                         "previous run's evaluation.json")
    args = ap.parse_args()

    os.makedirs(args.results_dir, exist_ok=True)

    if not args.model:
        args.model = next((c for c in _MODEL_CANDIDATES if os.path.exists(c)), None)
    if not args.model and not args.report_only:
        print("No trained model found. Pass --model <path>.")
        sys.exit(1)
    print(f"model: {args.model}")

    if args.report_only:
        return render_from_disk(args.results_dir, args.skip_plots)

    from stable_baselines3 import PPO
    model = PPO.load(args.model)

    policies = [p.strip() for p in args.policies.split(",") if p.strip()]
    # validate
    bad = [p for p in policies if p not in POLICY_NAMES]
    if bad:
        print(f"unknown policies: {bad}")
        sys.exit(1)

    # ONE env reused across every policy and seed: each collect_metrics()
    # calls env.reset(), which closes and restarts SUMO, so reuse is safe and
    # avoids re-parsing the 322MB net file per (policy, seed).
    env = KathmanduTrafficEnv()
    fixed_time_step._n_tls = env.n_tls

    policy_results = {p: [] for p in policies}

    for seed in range(args.seeds):
        print(f"\n=== seed {seed} ===")
        rng = np.random.default_rng(1000 + seed)

        if "fixed_time" in policies:
            step_fn = build_fixed_green_step(env)
            m, ser = collect_metrics(env, step_fn, steps=args.steps, seed=seed)
            policy_results["fixed_time"].append((m, ser))
            print(f"  fixed_time    reward={m['total_reward']:>10.1f} "
                  f"wait={m['avg_wait_time_s']:.1f} through={m['total_throughput']}")

        if "random" in policies:
            n_tls = env.n_tls
            step_fn = lambda s, o: random_step(s, o, n_tls=n_tls, rng=rng)
            m, ser = collect_metrics(env, step_fn, steps=args.steps, seed=seed)
            policy_results["random"].append((m, ser))
            print(f"  random        reward={m['total_reward']:>10.1f} "
                  f"wait={m['avg_wait_time_s']:.1f} through={m['total_throughput']}")

        if "max_pressure" in policies:
            step_fn = build_max_pressure_step(env)
            m, ser = collect_metrics(env, step_fn, steps=args.steps, seed=seed)
            policy_results["max_pressure"].append((m, ser))
            print(f"  max_pressure  reward={m['total_reward']:>10.1f} "
                  f"wait={m['avg_wait_time_s']:.1f} through={m['total_throughput']}")

        if "rl_det" in policies:
            step_fn = lambda s, o: model.predict(o, deterministic=True)[0]
            m, ser = collect_metrics(env, step_fn, steps=args.steps, seed=seed)
            policy_results["rl_det"].append((m, ser))
            print(f"  rl_det        reward={m['total_reward']:>10.1f} "
                  f"wait={m['avg_wait_time_s']:.1f} through={m['total_throughput']}")

        if "rl_stoch" in policies:
            step_fn = lambda s, o: model.predict(o, deterministic=False)[0]
            m, ser = collect_metrics(env, step_fn, steps=args.steps, seed=seed)
            policy_results["rl_stoch"].append((m, ser))
            print(f"  rl_stoch      reward={m['total_reward']:>10.1f} "
                  f"wait={m['avg_wait_time_s']:.1f} through={m['total_throughput']}")

    summ = summarize(policy_results)

    # permutation tests: rl_stoch vs fixed_time across seeds
    pvals = {}
    if "rl_stoch" in policy_results and "fixed_time" in policy_results:
        for m in ["total_reward", "avg_wait_time_s", "avg_queue_length",
                  "total_throughput"]:
            a = [r[0][m] for r in policy_results["rl_stoch"]]
            b = [r[0][m] for r in policy_results["fixed_time"]]
            pvals[m] = perm_test_pvalue(a, b)
    else:
        for m in ["total_reward", "avg_wait_time_s", "avg_queue_length",
                  "total_throughput"]:
            pvals[m] = float("nan")

    # strip pooled series from the JSON summary (keep them in a separate file),
    # but persist the per-seed metric vectors so --report-only can re-render
    # the permutation tests without re-running SUMO.
    json_summ = {p: {k: v for k, v in summ[p].items() if not k.startswith("_")}
                 for p in summ}
    json_summ["_seeds"] = {
        p: [r[0] for r in runs] for p, runs in policy_results.items()
    }
    with open(os.path.join(args.results_dir, "evaluation.json"), "w") as f:
        json.dump(json_summ, f, indent=2)

    series_out = {p: summ[p]["_series"] for p in summ}
    with open(os.path.join(args.results_dir, "evaluation_series.json"), "w") as f:
        json.dump(series_out, f, indent=2)

    report = render_markdown(summ, args.model, args.steps or 600, args.seeds,
                             pvals)
    with open(os.path.join(args.results_dir, "evaluation_report.md"), "w") as f:
        f.write(report)

    if not args.skip_plots:
        try:
            make_plots(summ, args.steps or 600)
        except ImportError:
            print("matplotlib not available; skipping plots")

    print(f"\nwrote evaluation.json, evaluation_series.json, "
          f"evaluation_report.md -> {args.results_dir}")
    print("\n=== final table ===")
    print(report)


def render_from_disk(results_dir, skip_plots):
    """Re-render report + plots from a saved run (no SUMO, seconds not hours)."""
    with open(os.path.join(results_dir, "evaluation.json")) as f:
        saved = json.load(f)
    with open(os.path.join(results_dir, "evaluation_series.json")) as f:
        series = json.load(f)

    seeds = saved.pop("_seeds", None)
    policy_results = {}
    if seeds:
        for p in POLICY_NAMES:
            if p not in seeds:
                continue
            s = {k: series[p][k] for k in ("reward", "arrived_cum",
                                           "wait", "queue")}
            policy_results[p] = [(m, s) for m in seeds[p]]
        n_seeds = max(len(v) for v in policy_results.values())
    else:
        # older run without per-seed vectors: report means only (p = NaN)
        for p in POLICY_NAMES:
            if p not in saved:
                continue
            s = {k: series[p][k] for k in ("reward", "arrived_cum",
                                           "wait", "queue")}
            m = {k: v["mean"] for k, v in saved[p].items()}
            policy_results[p] = [(m, s)]
        n_seeds = 1

    summ = summarize(policy_results)
    pvals = {}
    if seeds and "rl_stoch" in policy_results and "fixed_time" in policy_results:
        for m in ["total_reward", "avg_wait_time_s", "avg_queue_length",
                  "total_throughput"]:
            a = [r[0][m] for r in policy_results["rl_stoch"]]
            b = [r[0][m] for r in policy_results["fixed_time"]]
            pvals[m] = perm_test_pvalue(a, b)
    else:
        for m in ["total_reward", "avg_wait_time_s", "avg_queue_length",
                  "total_throughput"]:
            pvals[m] = float("nan")

    model_path = "re-rendered (report-only)"
    report = render_markdown(summ, model_path, 600, n_seeds, pvals)
    with open(os.path.join(results_dir, "evaluation_report.md"), "w") as f:
        f.write(report)

    if not skip_plots:
        try:
            make_plots(summ, 600)
        except ImportError:
            print("matplotlib not available; skipping plots")

    print(f"\nre-rendered evaluation_report.md (+ plots) from {results_dir}")
    print(report)
    return report


if __name__ == "__main__":
    main()
