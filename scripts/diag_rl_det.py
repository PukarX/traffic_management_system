"""
Diagnose the rl_det (greedy/argmax) collapse mechanism concretely, and
side-by-side with rl_stoch on the same seed.

For every action step we log, per TLS:
  * the action the policy REQUESTED
  * the TRUE current SUMO phase (traci.trafficlight.getPhase)
  * whether env.step actually issued a setPhase (switch) that step
  * the env's own phase-duration bookkeeping

Then we summarize:
  * requested-action distribution (how often each action 0..3 is picked)
  * true-phase type distribution (green / yellow / all-red)
  * per-TLS "stuck": longest run of the SAME requested action
  * switch frequency and MIN_GREEN compliance
  * reward trajectory for both policies

Usage:
    python3 scripts/diag_rl_det.py [--steps 200] [--seed 0]
"""

import argparse
import os
import sys

import numpy as np
import traci
from traci import constants as _C

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import KathmanduTrafficEnv, DELTA_TIME, MIN_GREEN  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_DIR = os.path.join(ROOT, "results/models")
DRIVE_MODELS = "/content/drive/MyDrive/smart-traffic-kathmandu/results/models"
_MODEL_CANDIDATES = [
    os.path.join(DRIVE_MODELS, "ppo_kathmandu_parallel_final.zip"),
    os.path.join(DRIVE_MODELS, "ppo_kathmandu_final.zip"),
    os.path.join(MODELS_DIR, "ppo_kathmandu_parallel_final.zip"),
    os.path.join(MODELS_DIR, "ppo_kathmandu_final.zip"),
]


def run_policy(env, model, deterministic, steps, seed):
    """Returns a log dict of requested actions, true phases, and switches."""
    obs, _ = env.reset(seed=seed)
    log = {
        "requested": [],   # list of np arrays (n_tls,) per step
        "true_phase": [],  # list of np arrays of SUMO phase index per step
        "switched": [],    # list of bool arrays: did env issue setPhase this step
        "reward": [],
        "cum_reward": [],
    }
    env_dur = {t: 0 for t in env.tls_ids}
    last_switch_step = {t: -1 for t in env.tls_ids}

    for st in range(steps):
        obs = np.asarray(obs, dtype=np.float32).reshape(1, -1)
        action, _ = model.predict(obs, deterministic=deterministic)
        action = action[0]
        log["requested"].append(np.asarray(action, dtype=int))

        before = np.array([traci.trafficlight.getPhase(t) for t in env.tls_ids])

        switched = np.zeros(len(env.tls_ids), dtype=bool)
        for i, tls_id in enumerate(env.tls_ids):
            if tls_id not in traci.trafficlight.getIDList():
                continue
            desired_phase = int(action[i])
            current_phase = before[i]
            dur = env_dur[tls_id]
            if desired_phase != current_phase and dur >= MIN_GREEN:
                n_phases = len(traci.trafficlight.getAllProgramLogics(tls_id)[0].phases)
                safe = desired_phase % n_phases
                if safe != current_phase:
                    traci.trafficlight.setPhase(tls_id, safe)
                    switched[i] = True
                    env_dur[tls_id] = 0
                    last_switch_step[tls_id] = st
                else:
                    env_dur[tls_id] += DELTA_TIME
            else:
                env_dur[tls_id] += DELTA_TIME

        for _ in range(DELTA_TIME):
            traci.simulationStep()

        log["switched"].append(switched)
        log["true_phase"].append(np.array(
            [traci.trafficlight.getPhase(t) for t in env.tls_ids], dtype=int))

        obs, reward, terminated, truncated, info = env._get_obs(), 0.0, False, False, {}
        # replicate env reward (negative total waiting time / 1000)
        total_wait = 0.0
        for tls_id in env.tls_ids:
            for lane in set(env._lanes_by_tls.get(tls_id, [])):
                r = traci.lane.getSubscriptionResults(lane)
                total_wait += r.get(_C.VAR_WAITING_TIME, 0.0)
        reward = -total_wait / 1000.0
        log["reward"].append(reward)
        log["cum_reward"].append(log["cum_reward"][-1] + reward if log["cum_reward"] else reward)

    return log


def summarize(log, model_path, deterministic, steps, tls_ids, phase_kind):
    req = np.stack(log["requested"])            # (steps, n_tls)
    tru = np.stack(log["true_phase"])           # (steps, n_tls)
    swt = np.stack(log["switched"])             # (steps, n_tls)

    name = "rl_det" if deterministic else "rl_stoch"
    print(f"\n================ {name} (steps={steps}) ================")
    print(f"cum reward: {log['cum_reward'][-1]:.1f}")

    for j, tid in enumerate(tls_ids):
        rj = req[:, j]
        tj = tru[:, j]
        sj = swt[:, j]
        kinds = np.array([phase_kind.get(tid, {}).get(p, "?") for p in tj])
        green_frac = (kinds == "GREEN").mean()
        yellow_frac = (kinds == "YELLOW").mean()
        red_frac = (kinds == "RED").mean()

        # longest run of the same requested action
        max_run = 1
        run = 1
        for k in range(1, len(rj)):
            if rj[k] == rj[k - 1]:
                run += 1
                max_run = max(max_run, run)
            else:
                run = 1

        uniq, counts = np.unique(rj, return_counts=True)
        act_hist = {int(u): int(c) for u, c in zip(uniq, counts)}
        switch_total = int(sj.sum())
        print(f"\n  {tid[:52]}")
        print(f"    requested action hist: {act_hist}   (longest same-action run: {max_run} steps)")
        print(f"    true phase: green {green_frac*100:5.1f}%  yellow {yellow_frac*100:5.1f}%  red {red_frac*100:5.1f}%")
        print(f"    setPhase calls: {switch_total}")

    # aggregate over TLS
    print("\n  --- aggregate over all TLS ---")
    green_frac_all = np.mean([1.0 if (phase_kind[t].get(p, "?") == "GREEN") else 0.0
                              for t, p in zip(np.tile(tls_ids, len(req)),
                                              np.concatenate([t for t in tru]).ravel())])
    req_all = req.ravel()
    uniq, counts = np.unique(req_all, return_counts=True)
    print(f"  requested action hist (pooled): "
          f"{ {int(u): float(c) / len(req_all) * 100 for u, c in zip(uniq, counts)} }")
    print(f"  switch rate: {swt.mean()*100:.1f}% of action steps")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=200)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--model", default=None)
    args = ap.parse_args()

    if not args.model:
        args.model = next((c for c in _MODEL_CANDIDATES if os.path.exists(c)), None)
    if not args.model:
        print("no model found")
        sys.exit(1)
    print(f"model: {args.model}")

    from stable_baselines3 import PPO
    model = PPO.load(args.model)

    # phase-kind map per TLS (green/yellow/red) from the net's program 0
    import re
    phase_kind = {}
    with open(os.path.join(ROOT, "data/kathmandu.net.xml"), errors="replace") as f:
        cur = None
        phases = []
        for line in f:
            ls = line.lstrip()
            if ls.startswith("<tlLogic "):
                cur = re.search(r'id="([^"]+)"', line).group(1)
                phases = []
            elif cur and ls.startswith("<phase "):
                dur = re.search(r'duration="(\d+)"', line).group(1)
                st = re.search(r'state="([^"]+)"', line).group(1)
                n_g = sum(1 for ch in st if ch in "Gg")
                n_y = sum(1 for ch in st if ch in "Yy")
                kind = "GREEN" if n_g > 0 else ("YELLOW" if n_y > 0 else "RED")
                phases.append((int(dur), kind))
            elif cur and ls.startswith("</tlLogic>"):
                phase_kind[cur] = {i: kind for i, (_, kind) in enumerate(phases)}
                cur = None

    env = KathmanduTrafficEnv()
    # warm up subscription bookkeeping
    env.reset(seed=args.seed)
    tls_ids = list(env.tls_ids)

    det_log = run_policy(env, model, True, args.steps, args.seed)
    summarize(det_log, args.model, True, args.steps, tls_ids, phase_kind)

    st_log = run_policy(env, model, False, args.steps, args.seed)
    summarize(st_log, args.model, False, args.steps, tls_ids, phase_kind)

    # side-by-side reward
    print("\n================ side-by-side reward (same seed) ================")
    print(f"  rl_det   cum_reward {det_log['cum_reward'][-1]:>10.1f}")
    print(f"  rl_stoch cum_reward {st_log['cum_reward'][-1]:>10.1f}")
    print(f"  ratio {det_log['cum_reward'][-1] / st_log['cum_reward'][-1]:.2f}x")

    env.close()


if __name__ == "__main__":
    main()
