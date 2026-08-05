"""
Manual training loop for city TLS.
Avoids PPO's subprocess issues by running in the main process.
Includes periodic checkpointing to prevent data loss on crashes.
"""

import os, sys, time, numpy as np, torch
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ["SUMO_HOME"] = "/opt/homebrew/lib/python3.14/site-packages/sumo"

from env.sumo_env import KathmanduTrafficEnv, CITY_TLS
from stable_baselines3 import PPO
from stable_baselines3.common.utils import set_random_seed

# Training config
N_STEPS = 2048
BATCH_SIZE = 64
N_EPOCHS = 10
LR = 3e-4
GAMMA = 0.99
TOTAL_TIMESTEPS = 150_000
CHECKPOINT_FREQ = 10_000  # Save every 10K steps

def main():
    set_random_seed(42)
    
    # Setup
    env = KathmanduTrafficEnv(tls_ids=CITY_TLS[:10])
    obs, _ = env.reset()

    # Load model
    model = PPO.load("results/models/ppo_kathmandu_final.zip")
    model.learning_rate = LR
    model.env = env  # replace env
    model.n_steps = N_STEPS
    model.batch_size = BATCH_SIZE
    model.n_epochs = N_EPOCHS
    model.gamma = GAMMA
    model.verbose = 1

    print(f"Training city TLS for {TOTAL_TIMESTEPS} timesteps...")
    print(f"Checkpoints every {CHECKPOINT_FREQ} steps")
    start = time.time()
    timesteps_so_far = 0
    last_checkpoint = 0

    try:
        while timesteps_so_far < TOTAL_TIMESTEPS:
            action, _ = model.predict(obs, deterministic=False)
            obs, reward, terminated, truncated, info = env.step(action)
            timesteps_so_far += 1

            if terminated or truncated:
                obs, _ = env.reset()

            # Periodic checkpointing
            if timesteps_so_far - last_checkpoint >= CHECKPOINT_FREQ:
                checkpoint_path = f"results/models/ppo_kathmandu_city_checkpoint_{timesteps_so_far}"
                model.save(checkpoint_path)
                elapsed = time.time() - start
                print(f"  Checkpoint saved: {checkpoint_path} | "
                      f"Step {timesteps_so_far:>6d} | Time: {elapsed/60:.1f} min", flush=True)
                last_checkpoint = timesteps_so_far

            if timesteps_so_far % 500 == 0:
                elapsed = time.time() - start
                print(f"  Step {timesteps_so_far:>6d} | Reward: {reward:.2f} | "
                      f"Elapsed: {elapsed:.0f}s | Rate: {timesteps_so_far/elapsed:.1f} steps/s", flush=True)

    except KeyboardInterrupt:
        print("\nInterrupted by user, saving checkpoint...")
    except Exception as e:
        print(f"\nError: {e}")
        import traceback
        traceback.print_exc()
    finally:
        # Final save
        model.save("results/models/ppo_kathmandu_city_v1")
        elapsed = time.time() - start
        print(f"\nDone! Saved to results/models/ppo_kathmandu_city_v1.zip")
        print(f"Total time: {elapsed/60:.1f} minutes")
        print(f"Total steps: {timesteps_so_far}")
        env.close()

if __name__ == "__main__":
    main()
