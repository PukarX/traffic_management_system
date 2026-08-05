#!/usr/bin/env python3
"""
Micro-benchmark: wall-time per env step vs worker count and SUMO --threads.

NOT a training run. It mirrors train_parallel.py's SubprocVecEnv path to
isolate the parallelism overhead hypotheses:

  A) CPU oversubscription from SUMO default threading
     (each of K SUMO processes spawns up to N threads on a shared pool)
  B) per-episode SUMO restart cost (reset = full SUMO boot + net re-parse)
  C) TraCI call overhead at K-way concurrency

Usage:
  python3 scripts/benchmark_parallel.py --workers 1 2 4 8 --threads auto 1
"""
import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("SUMO_HOME", "/opt/homebrew/lib/python3.14/site-packages/sumo")

import numpy as np
import traci

_real_start = traci.start


def _inject_threads(cmd, **kw):
    n = os.environ.get("SUMO_THREADS", "")
    if n and "--threads" not in cmd:
        cmd = list(cmd) + ["--threads", n]
    return _real_start(cmd, **kw)


traci.start = _inject_threads

from stable_baselines3.common.vec_env import DummyVecEnv, SubprocVecEnv  # noqa: E402
from env.sumo_env import KathmanduTrafficEnv  # noqa: E402


def make_env(rank):
    def _f():
        return KathmanduTrafficEnv(port=8813 + rank)
    return _f


def measure_boot():
    env = KathmanduTrafficEnv(port=8999)
    t0 = time.time()
    env.reset()
    boot = time.time() - t0
    env.close()
    return boot


def run_trial(n_workers, n_steps, n_warmup):
    if n_workers == 1:
        env = DummyVecEnv([make_env(0)])
    else:
        # fork: children inherit the parent's patched traci.start (threads hook)
        env = SubprocVecEnv([make_env(i) for i in range(n_workers)],
                            start_method="fork")
    rng = np.random.default_rng(7)
    _ = env.reset()
    for _ in range(n_warmup):
        env.step(rng.integers(0, 4, size=(n_workers, 10)))
    t0 = time.time()
    for _ in range(n_steps):
        env.step(rng.integers(0, 4, size=(n_workers, 10)))
    dt = time.time() - t0
    env.close()
    return n_steps / dt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4, 8])
    ap.add_argument("--threads", type=str, nargs="+", default=["auto"],
                    help="'auto' (leave SUMO default) or explicit int like '1'")
    ap.add_argument("--steps", type=int, default=100)
    ap.add_argument("--warmup", type=int, default=5)
    args = ap.parse_args()

    print(f"machine cores: {os.cpu_count()}")
    print(f"measure_boot (single SUMO start + net parse + traci connect): "
          f"{measure_boot():.1f}s")
    print(f"{'threads':<7} {'workers':<7} {'agg steps/s':<12} {'per-worker steps/s':<18} {'s/step/worker':<14}")
    for t in args.threads:
        if t == "auto":
            os.environ.pop("SUMO_THREADS", None)
        else:
            os.environ["SUMO_THREADS"] = t
        for w in args.workers:
            rate = run_trial(w, args.steps, args.warmup)
            print(f"{t:<7} {w:<7} {rate:<12.2f} {rate / w:<18.2f} {w / rate:<14.3f}")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
