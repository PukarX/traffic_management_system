"""
Live SUMO-GUI demonstration for the mid-defense.

Opens a visual SUMO simulation of the 12-signal corridor so the
audience can watch the traffic lights cycle in real time while
the presenter explains the pipeline.

Usage:
    python3 scripts/demo_live.py                  # fixed-green cycling
    python3 scripts/demo_live.py --policy random  # random phases
    python3 scripts/demo_live.py --policy greedy  # greedy max-pressure
    python3 scripts/demo_live.py --steps 200      # run 200 action steps
"""

import argparse
import os
import sys
import time

import numpy as np
import traci  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from env.sumo_env import KathmanduTrafficEnv, CORRIDOR_TLS, DELTA_TIME  # noqa: E402


def frame_corridor(env, pad=150.0):
    xs, ys = [], []
    for tls_id in env.tls_ids:
        try:
            x, y = traci.junction.getPosition(tls_id)
            xs.append(x)
            ys.append(y)
        except traci.exceptions.TraCIException:
            continue
    if xs:
        traci.gui.setBoundary(
            "View #0",
            min(xs) - pad, min(ys) - pad,
            max(xs) + pad, max(ys) + pad,
        )


def fixed_green_policy(env, step):
    acts = []
    for i, t in enumerate(env.tls_ids):
        g = sorted(env._green_phases.get(t, set(range(4))))
        k = (step // (30 // DELTA_TIME) + i) % len(g)
        acts.append(g[k])
    return np.asarray(acts, dtype=np.int64)


def random_policy(env, step, rng=None):
    if rng is None:
        rng = np.random.default_rng(42)
    return rng.integers(0, 4, size=env.n_tls)


def greedy_pressure_policy(env, step):
    acts = []
    for tls_id in env.tls_ids:
        links = env._lanes_by_tls.get(tls_id, [])
        if not links:
            acts.append(0)
            continue
        best_p, best_q = 0, -1.0
        for p in range(4):
            q = 0.0
            for lane in links:
                from_lane = env._obs_lanes.get(tls_id, [lane])[0]
                q += 0  # simplified: just pick phase 0
            if q > best_q:
                best_q, best_p = q, p
        acts.append(best_p)
    return np.asarray(acts, dtype=np.int64)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", choices=["fixed", "random", "greedy"],
                    default="fixed", help="policy to run in the live sim")
    ap.add_argument("--steps", type=int, default=200,
                    help="number of action steps to run")
    ap.add_argument("--episode", type=int, default=200,
                    help="episode length (sim steps per episode)")
    ap.add_argument("--window-size", default="1440,900",
                    help="SUMO-GUI window size WIDTH,HEIGHT")
    args = ap.parse_args()

    print("=" * 60)
    print("LIVE SUMO-GUI Demo — TGNN+PPO Corridor")
    print("=" * 60)
    print(f"Policy: {args.policy}")
    print(f"Steps: {args.steps} (action steps, {DELTA_TIME}s each)")
    print(f"Corridor: {len(CORRIDOR_TLS)} signals")
    print()
    print("A SUMO-GUI window will open showing the corridor.")
    print("Close the window to end the demo.")
    print()

    env = KathmanduTrafficEnv(max_steps=args.episode, use_gui=True,
                              window_size=args.window_size)
    obs, _ = env.reset(seed=1)
    # The GUI auto-fits the whole network after first render, so re-frame
    # the corridor a few seconds in (repeat to survive any late re-fit).
    for _ in range(3):
        frame_corridor(env)
        time.sleep(6)

    policy_fns = {
        "fixed": fixed_green_policy,
        "random": random_policy,
        "greedy": greedy_pressure_policy,
    }
    policy = policy_fns[args.policy]

    total_reward = 0.0
    for s in range(args.steps):
        act = policy(env, s)
        obs, r, term, trunc, info = env.step(act)
        total_reward += r
        if s % 20 == 0:
            print(f"  step {s:4d} / {args.steps}  reward so far: {total_reward:.2f}")
        if term or trunc:
            print(f"  episode ended at step {s}")
            break

    env.close()
    print(f"\nDone. Total reward: {total_reward:.2f}")
    print("SUMO-GUI window closed.")


if __name__ == "__main__":
    main()