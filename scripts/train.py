"""
Train DQN agent on Kathmandu traffic signal control.
Uses PPO from Stable-Baselines3 with the SUMO Gymnasium environment.
"""

import os
import sys
import numpy as np
import torch
from stable_baselines3 import PPO
from stable_baselines3.common.env_checker import check_env
from stable_baselines3.common.callbacks import EvalCallback, CheckpointCallback
from stable_baselines3.common.monitor import Monitor

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import KathmanduTrafficEnv

RESULTS_DIR = os.path.join(os.path.dirname(__file__), "../results")
MODELS_DIR = os.path.join(os.path.dirname(__file__), "../results/models")
os.makedirs(RESULTS_DIR, exist_ok=True)
os.makedirs(MODELS_DIR, exist_ok=True)

# Training config
TOTAL_TIMESTEPS = 500_000
N_STEPS = 2048
BATCH_SIZE = 64
N_EPOCHS = 10
LEARNING_RATE = 3e-4
GAMMA = 0.99


def make_env(tls_ids=None):
    env = KathmanduTrafficEnv(tls_ids=tls_ids)
    env = Monitor(env, RESULTS_DIR)
    return env


def train():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--timesteps", type=int, default=500_000)
    parser.add_argument("--resume", default=None, help="Path to existing model to continue training")
    parser.add_argument("--city", action="store_true", help="Use main Kathmandu city TLS")
    args, _ = parser.parse_known_args()

    global TOTAL_TIMESTEPS
    TOTAL_TIMESTEPS = args.timesteps

    tls_ids = None
    if args.city:
        from env.sumo_env import CITY_TLS
        tls_ids = CITY_TLS[:10]
        print(f"Using city TLS: yes ({len(tls_ids)} intersections)")

    print("Initialising Kathmandu Traffic Environment...")
    env = make_env(tls_ids=tls_ids)

    print("Setting up PPO agent...")
    if args.resume and os.path.exists(args.resume):
        print(f"Loading existing model from: {args.resume}")
        model = PPO.load(args.resume, env=env, device="auto")
        model.learning_rate = LEARNING_RATE  # reset lr for fine-tuning
        print("Continuing training from checkpoint...")
    else:
        model = PPO(
            policy="MlpPolicy",
            env=env,
            n_steps=N_STEPS,
            batch_size=BATCH_SIZE,
            n_epochs=N_EPOCHS,
            learning_rate=LEARNING_RATE,
            gamma=GAMMA,
            gae_lambda=0.95,
            clip_range=0.2,
            ent_coef=0.01,
            verbose=1,
            tensorboard_log=os.path.join(RESULTS_DIR, "tensorboard"),
            device="auto",
        )

    checkpoint_cb = CheckpointCallback(
        save_freq=10_000,
        save_path=MODELS_DIR,
        name_prefix="ppo_kathmandu",
    )

    print(f"Training for {TOTAL_TIMESTEPS:,} timesteps...")
    model.learn(
        total_timesteps=TOTAL_TIMESTEPS,
        callback=[checkpoint_cb],
        progress_bar=True,
    )

    model.save(os.path.join(MODELS_DIR, "ppo_kathmandu_final"))
    print("Training complete. Model saved.")
    env.close()


if __name__ == "__main__":
    train()
