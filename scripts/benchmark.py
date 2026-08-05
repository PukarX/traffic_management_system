#!/usr/bin/env python3
"""
Benchmark two PPO models against each other.
Runs both models on the same simulation and compares metrics.
"""
import os
import sys
import time
import numpy as np
import traci
import sumolib

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ["SUMO_HOME"] = "/opt/homebrew/lib/python3.14/site-packages/sumo"

from stable_baselines3 import PPO
from env.sumo_env import CITY_TLS, NET_FILE, CONFIG_FILE, DELTA_TIME, MIN_GREEN, MAX_STEPS


def run_benchmark(model_path, label, num_episodes=3, steps_per_episode=3600):
    """Run a model and collect metrics."""
    print(f"\n{'='*60}")
    print(f"Benchmarking: {label}")
    print(f"Model: {model_path}")
    print(f"Episodes: {num_episodes}, Steps per episode: {steps_per_episode}")
    print(f"{'='*60}")
    
    # Load model
    model = PPO.load(model_path)
    
    # Create environment (model.env is None after load)
    from env.sumo_env import KathmanduTrafficEnv
    env = KathmanduTrafficEnv(tls_ids=CITY_TLS[:10])
    
    # Storage for metrics
    episode_rewards = []
    episode_speeds = []
    episode_waits = []
    episode_halts = []
    episode_throughputs = []
    
    for episode in range(num_episodes):
        print(f"\nEpisode {episode + 1}/{num_episodes}:")
        
        # Reset environment (starts SUMO internally)
        obs, _ = env.reset()
        step = 0
        episode_reward = 0
        episode_speed = 0
        episode_wait = 0
        episode_halt = 0
        episode_arrived = 0
        
        start_time = time.time()
        
        while step < steps_per_episode:
            action, _ = model.predict(obs, deterministic=True)
            obs, reward, terminated, truncated, info = env.step(action)
            
            episode_reward += reward
            
            # Collect metrics
            if step % 10 == 0:  # Sample every 10 steps for efficiency
                vehicles = traci.vehicle.getIDList()
                if vehicles:
                    speeds = [traci.vehicle.getSpeed(v) for v in vehicles[:100]]
                    episode_speed += np.mean(speeds) if speeds else 0
                
                total_wait = 0
                total_halt = 0
                for tls_id in CITY_TLS[:10]:
                    if tls_id in traci.trafficlight.getIDList():
                        for lane in set(traci.trafficlight.getControlledLanes(tls_id)):
                            total_wait += traci.lane.getWaitingTime(lane)
                            total_halt += traci.lane.getLastStepHaltingNumber(lane)
                episode_wait += total_wait
                episode_halt += total_halt
            
            episode_arrived = traci.simulation.getArrivedNumber()
            step += 1
            
            if step % 500 == 0:
                elapsed = time.time() - start_time
                print(f"  Step {step:>4d}/{steps_per_episode} | Time: {elapsed:.1f}s | "
                      f"Reward: {reward:.2f} | Arrived: {episode_arrived}")
        
        env.close()
        
        # Store episode metrics
        episode_rewards.append(episode_reward)
        episode_speeds.append(episode_speed / max(1, steps_per_episode // 10))
        episode_waits.append(episode_wait / max(1, steps_per_episode // 10))
        episode_halts.append(episode_halt / max(1, steps_per_episode // 10))
        episode_throughputs.append(episode_arrived)
    
    # Calculate statistics
    results = {
        'label': label,
        'model': model_path,
        'episodes': num_episodes,
        'avg_reward': np.mean(episode_rewards),
        'std_reward': np.std(episode_rewards),
        'avg_speed': np.mean(episode_speeds),
        'std_speed': np.std(episode_speeds),
        'avg_wait': np.mean(episode_waits),
        'std_wait': np.std(episode_waits),
        'avg_halt': np.mean(episode_halts),
        'std_halt': np.std(episode_halts),
        'avg_throughput': np.mean(episode_throughputs),
        'std_throughput': np.std(episode_throughputs),
    }
    
    return results


def print_comparison(results1, results2):
    """Print a comparison table."""
    print(f"\n{'='*80}")
    print("BENCHMARK COMPARISON")
    print(f"{'='*80}")
    
    metrics = [
        ('Average Reward', 'avg_reward', True),
        ('Average Speed (m/s)', 'avg_speed', True),
        ('Average Wait Time (s)', 'avg_wait', False),
        ('Average Halting Vehicles', 'avg_halt', False),
        ('Average Throughput', 'avg_throughput', True),
    ]
    
    print(f"\n{'Metric':<30} {'Model 1':<20} {'Model 2':<20} {'Winner':<10}")
    print("-" * 80)
    
    for name, key, higher_is_better in metrics:
        val1 = results1[key]
        val2 = results2[key]
        
        if higher_is_better:
            winner = "Model 1" if val1 > val2 else "Model 2" if val2 > val1 else "Tie"
        else:
            winner = "Model 1" if val1 < val2 else "Model 2" if val2 < val1 else "Tie"
        
        print(f"{name:<30} {val1:<20.2f} {val2:<20.2f} {winner:<10}")
    
    print(f"\n{'='*80}")


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Benchmark two PPO models')
    parser.add_argument('--model1', required=True, help='Path to first model')
    parser.add_argument('--model2', required=True, help='Path to second model')
    parser.add_argument('--label1', default='Model 1', help='Label for first model')
    parser.add_argument('--label2', default='Model 2', help='Label for second model')
    parser.add_argument('--episodes', type=int, default=3, help='Number of episodes per model')
    parser.add_argument('--steps', type=int, default=3600, help='Steps per episode')
    args = parser.parse_args()
    
    # Verify models exist
    for model_path in [args.model1, args.model2]:
        if not os.path.exists(model_path):
            print(f"Error: Model not found: {model_path}")
            sys.exit(1)
    
    print("Starting benchmark...")
    start_total = time.time()
    
    # Run benchmarks
    results1 = run_benchmark(args.model1, args.label1, args.episodes, args.steps)
    results2 = run_benchmark(args.model2, args.label2, args.episodes, args.steps)
    
    # Print comparison
    print_comparison(results1, results2)
    
    elapsed = time.time() - start_total
    print(f"\nTotal benchmark time: {elapsed/60:.1f} minutes")


if __name__ == "__main__":
    main()
