"""
Parallel PPO training harness for KathmanduTrafficEnv.

- SubprocVecEnv with one SUMO worker per process (per-worker TraCI port).
- Checkpointing every --save-freq timesteps (resumable with --resume).
- Designed to run from Google Colab against the real env/sumo_env.py
  (single source of truth): point --save-dir at a Drive folder.
"""

import argparse
import os
import sys
import time
from functools import partial

import numpy as np
import torch
from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import BaseCallback, CheckpointCallback
from stable_baselines3.common.env_util import SubprocVecEnv
from stable_baselines3.common.monitor import Monitor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from env.sumo_env import KathmanduTrafficEnv  # noqa: E402

N_STEPS = 2048
BATCH_SIZE = 64
N_EPOCHS = 10
LEARNING_RATE = 3e-4
GAMMA = 0.99
GAE_LAMBDA = 0.95
CLIP_RANGE = 0.2
ENT_COEF = 0.01


def make_env(rank, base_port, monitor_dir, route_file=None):
    def _init():
        os.makedirs(monitor_dir, exist_ok=True)
        env = KathmanduTrafficEnv(port=base_port + rank, route_file=route_file)
        return Monitor(env, os.path.join(monitor_dir, f"rank_{rank}"))
    return _init


def build_model(vec_env, resume=None, device="auto", n_steps=N_STEPS,
                features="mlp", graph_path=None):
    policy_kwargs = {}
    if features == "tgnn":
        from models.tgnn_extractor import TGNFeatureExtractor  # noqa: E402
        policy_kwargs = {
            "features_extractor_class": TGNFeatureExtractor,
            "features_extractor_kwargs": {"graph_path": graph_path},
        }
    if resume and os.path.exists(resume):
        print(f"[resume] loading {resume}")
        model = PPO.load(resume, env=vec_env, device=device)
        model.learning_rate = LEARNING_RATE
        print(f"[resume] model uses n_steps={model.n_steps} (saved value kept; "
              f"rollout buffer sized at construction)")
        return model, True
    model = PPO(
        policy="MlpPolicy",
        env=vec_env,
        n_steps=n_steps,
        batch_size=BATCH_SIZE,
        n_epochs=N_EPOCHS,
        learning_rate=LEARNING_RATE,
        gamma=GAMMA,
        gae_lambda=GAE_LAMBDA,
        clip_range=CLIP_RANGE,
        ent_coef=ENT_COEF,
        verbose=1,
        device=device,
        policy_kwargs=policy_kwargs,
    )
    return model, False


class TimeLimitCallback(BaseCallback):
    """Stop learning cleanly at a wall-clock deadline, saving a resumable checkpoint.

    The checkpoint uses the same ``ppo_kathmandu_{steps}_steps`` naming as
    CheckpointCallback so the notebook's auto-resume picks it up on the next
    sitting. Works for chunked training across sessions (local <-> Colab).
    """

    def __init__(self, time_limit: float, save_path: str,
                 name_prefix: str = "ppo_kathmandu", verbose: int = 0):
        super().__init__(verbose=verbose)
        self.time_limit = float(time_limit)
        self.save_path = save_path
        self.name_prefix = name_prefix
        self.t0 = None

    def _on_step(self):
        return True

    def _on_training_start(self):
        self.t0 = time.time()

    def _on_rollout_end(self):
        elapsed = time.time() - self.t0
        if elapsed < self.time_limit:
            return True
        step = self.model.num_timesteps
        path = os.path.join(self.save_path, f"{self.name_prefix}_{step}_steps")
        self.model.save(path)
        if self.verbose:
            print(
                f"\n[time-limit] reached {elapsed:.0f}s >= {self.time_limit:.0f}s; "
                f"checkpoint saved: {path}. Stopping cleanly - resume next sitting."
            )
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-workers", type=int, default=12)
    ap.add_argument("--n-steps", type=int, default=N_STEPS)
    ap.add_argument("--base-port", type=int, default=8813)
    ap.add_argument("--total-timesteps", type=int, default=500_000)
    ap.add_argument("--save-freq", type=int, default=10_000)
    ap.add_argument("--time-limit", type=float, default=None,
                    help="wall-clock budget in seconds; stops at a rollout boundary "
                         "and saves a resumable checkpoint (for chunked training)")
    ap.add_argument("--save-dir", default=os.path.join(ROOT, "results/models"))
    ap.add_argument("--monitor-dir", default=os.path.join(ROOT, "results/monitors"))
    ap.add_argument("--tensorboard-log", default=os.path.join(ROOT, "results/tensorboard"))
    ap.add_argument("--resume", default=None)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--features", choices=["mlp", "tgnn"], default="mlp",
                    help="mlp = plain MlpPolicy baseline; tgnn = TGNN feature extractor")
    ap.add_argument("--graph-path",
                    default=os.path.join(ROOT, "results/road_graph.json"))
    ap.add_argument("--device", default="auto",
                    help="torch device for PPO (auto|cpu|cuda); prefer cpu for MLP policies")
    args = ap.parse_args()

    os.makedirs(args.save_dir, exist_ok=True)
    os.makedirs(args.monitor_dir, exist_ok=True)
    os.makedirs(args.tensorboard_log, exist_ok=True)

    vec_env = SubprocVecEnv(
        [make_env(i, args.base_port, args.monitor_dir) for i in range(args.n_workers)]
    )

    model, resumed = build_model(vec_env, resume=args.resume, device=args.device,
                                 n_steps=args.n_steps, features=args.features,
                                 graph_path=args.graph_path)
    model.set_random_seed(args.seed)

    # SB3's learn(reset_num_timesteps=False) ADDS the current num_timesteps to
    # the passed total (see BaseAlgorithm._setup_learn), i.e. it treats the
    # argument as "additional steps". args.total_timesteps is an ABSOLUTE
    # target, so on resume we must hand it the remaining steps or the run
    # silently over-trains by the resumed amount.
    start_step = model.num_timesteps
    remaining = args.total_timesteps - start_step
    if remaining <= 0:
        print(f"[train] already at/past target: {start_step} >= "
              f"{args.total_timesteps}; nothing to run. Saving final model.")
        final_path = os.path.join(args.save_dir, "ppo_kathmandu_parallel_final")
        model.save(final_path)
        print(f"[train] final model saved: {final_path}")
        vec_env.close()
        return
    print(
        f"[train] workers={args.n_workers} absolute_target={args.total_timesteps} "
        f"resumed={resumed} start_step={start_step} remaining={remaining} "
        f"save_freq={args.save_freq}"
    )

    cb = CheckpointCallback(
        save_freq=args.save_freq,
        save_path=args.save_dir,
        name_prefix="ppo_kathmandu",
        verbose=1,
    )
    callbacks = [cb]
    if args.time_limit:
        callbacks.append(
            TimeLimitCallback(args.time_limit, args.save_dir, verbose=1)
        )

    t0 = time.time()
    model.learn(
        total_timesteps=remaining,
        callback=callbacks,
        reset_num_timesteps=not resumed,
        tb_log_name=f"PPO_parallel_{args.n_workers}w",
        progress_bar=True,
    )
    dt = time.time() - t0
    steps_done = model.num_timesteps
    steps_per_s = steps_done / dt
    print(f"[train] done in {dt:.1f}s -> {steps_done} actual steps -> {steps_per_s:.1f} steps/s (aggregate over {args.n_workers} workers)")
    print(f"[train] per-worker implied: {steps_per_s / args.n_workers:.2f} steps/s")
    final_path = os.path.join(args.save_dir, "ppo_kathmandu_parallel_final")
    model.save(final_path)
    print(f"[train] final model saved: {final_path}")
    vec_env.close()


if __name__ == "__main__":
    main()
