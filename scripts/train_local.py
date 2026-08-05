"""
Local training — no subprocess issues.
Runs SUMO inline, trains PPO, saves model.
"""
import os, sys, time, numpy as np

os.environ["SUMO_HOME"] = "/opt/homebrew/lib/python3.14/site-packages/sumo"
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import KathmanduTrafficEnv, CITY_TLS
from stable_baselines3 import PPO

env = KathmanduTrafficEnv(tls_ids=CITY_TLS[:10])
model = PPO.load("results/models/ppo_kathmandu_final.zip")
model.learning_rate = 3e-4

TOTAL = 50000  # ~20 min on M5
print(f"Training city TLS for {TOTAL} steps...")

obs, _ = env.reset()
rollout_obs, rollout_acts, rollout_rewards, rollout_dones = [], [], [], []
step = 0
start = time.time()

while step < TOTAL:
    action, _ = model.policy.predict(obs, deterministic=False)
    next_obs, reward, done, trunc, info = env.step(action)

    rollout_obs.append(obs)
    rollout_acts.append(action)
    rollout_rewards.append(reward)
    rollout_dones.append(done)

    if len(rollout_obs) >= 512 or done:
        model.rollout_buffer = None
        model.collect_rollouts(
            env, callback=None, rollout_buffer=model.rollout_buffer,
            n_rollout_steps=len(rollout_obs)
        )
        model.train()
        rollout_obs, rollout_acts, rollout_rewards, rollout_dones = [], [], [], []

    if done:
        obs, _ = env.reset()
    else:
        obs = next_obs

    step += 1
    if step % 500 == 0:
        elapsed = time.time() - start
        print(f"  Step {step:>5}/{TOTAL} | Reward: {reward:.2f} | {elapsed:.0f}s", flush=True)

model.save("results/models/ppo_kathmandu_city_final")
print(f"\nDone! Model saved. Time: {(time.time()-start)/60:.1f} min")
env.close()
