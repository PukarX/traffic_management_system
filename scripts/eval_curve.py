"""
Learning-curve evaluation: reward of the trained policy at successive training
checkpoints, so the supervisor can see that PPO actually improved over the
500K-step run (not just a lucky final artifact).

Evaluates the July-18 checkpoint series (ppo_kathmandu_<N>_steps.zip, every
10K) and the final parallel model, all with the SAME protocol (stochastic
rollout, fixed seed) so the numbers are directly comparable.

Usage:
    python3 scripts/eval_curve.py                    # default checkpoint list
    python3 scripts/eval_curve.py --steps 300 --seeds 2
"""

import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import KathmanduTrafficEnv  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_DIR = os.path.join(ROOT, "results/models")

# July-18 single-worker run, checkpointed every 10K steps; the "parallel"
# run (Dec-01 of 2026 artifact) supersedes it but has no local intermediate
# checkpoints (they live on Drive). For the curve we use the July-18 series +
# the final parallel model as its terminal point.
DEFAULT_CHECKPOINTS = [
    "ppo_kathmandu_100000_steps.zip",
    "ppo_kathmandu_200000_steps.zip",
    "ppo_kathmandu_300000_steps.zip",
    "ppo_kathmandu_400000_steps.zip",
    "ppo_kathmandu_500000_steps.zip",
    "ppo_kathmandu_parallel_final.zip",
]


def eval_model(model, steps, seed):
    import traci
    from stable_baselines3 import PPO
    model = PPO.load(model)
    env = KathmanduTrafficEnv()
    obs, _ = env.reset(seed=seed)
    total_reward = 0.0
    total_served = 0
    for _ in range(steps):
        obs, reward, terminated, truncated, _ = env.step(
            model.predict(obs, deterministic=False)[0])
        total_reward += reward
        total_served += traci.simulation.getArrivedNumber()
        if terminated or truncated:
            break
    env.close()
    return total_reward, total_served


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models-dir", default=MODELS_DIR)
    ap.add_argument("--steps", type=int, default=200,
                    help="steps per checkpoint eval (keep small; curve only "
                         "needs a comparable trend)")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--out", default=os.path.join(ROOT, "results",
                                                  "learning_curve.json"))
    args = ap.parse_args()

    checkpoints = [os.path.join(args.models_dir, c) for c in DEFAULT_CHECKPOINTS]
    checkpoints = [c for c in checkpoints if os.path.exists(c)]
    if not checkpoints:
        print("no checkpoints found in", args.models_dir)
        sys.exit(1)

    rows = []
    for c in checkpoints:
        name = os.path.basename(c)
        # extract timesteps from filename (e.g. ppo_kathmandu_300000_steps -> 300000)
        try:
            ts = int(name.split("_")[2])
        except (IndexError, ValueError):
            ts = None
        rewards = []
        served = []
        for seed in range(args.seeds):
            r, s = eval_model(c, args.steps, seed)
            rewards.append(r)
            served.append(s)
            print(f"  {name} seed={seed} reward={r:.1f} served={s}")
        rows.append({
            "checkpoint": name,
            "timesteps": ts,
            "mean_reward": float(np.mean(rewards)),
            "std_reward": float(np.std(rewards)),
            "mean_served": float(np.mean(served)),
            "steps_eval": args.steps,
        })

    # order by timesteps ascending, parallel_final last (ts=None)
    rows.sort(key=lambda r: (r["timesteps"] is None, r["timesteps"] or 0))
    with open(args.out, "w") as f:
        json.dump(rows, f, indent=2)
    print(f"\nwrote {args.out}")
    for r in rows:
        print(f"  ts={r['timesteps']}  reward={r['mean_reward']:.1f} ± "
              f"{r['std_reward']:.1f}  served={r['mean_served']:.1f}")


if __name__ == "__main__":
    main()
