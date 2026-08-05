"""
Connect RL agent to an already-running SUMO GUI instance.
Usage:
  Terminal 1: DISPLAY=:0 sumo-gui -c data/kathmandu.sumocfg --remote-port 54010
  Terminal 2: python3 scripts/demo_connect.py --port 54010 --model results/models/ppo_kathmandu_final.zip
"""

import os, sys, time, argparse, numpy as np, traci
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import KathmanduTrafficEnv


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=54010, help="TraCI port")
    parser.add_argument("--model", default=None, help="Trained model path")
    parser.add_argument("--steps", type=int, default=3600)
    args = parser.parse_args()

    model = None
    if args.model and os.path.exists(args.model):
        from stable_baselines3 import PPO
        model = PPO.load(args.model)

    env = KathmanduTrafficEnv(tls_ids=None)
    env.close()

    print(f"Connecting to SUMO GUI on port {args.port}...")
    traci.init(args.port)
    print("Connected! Press Ctrl+C to stop.")

    for tls_id in env.tls_ids:
        if tls_id in traci.trafficlight.getIDList():
            traci.trafficlight.setPhase(tls_id, 0)

    step = 0
    while step < args.steps:
        obs = []
        for tls_id in env.tls_ids:
            tls_obs = []
            if tls_id in traci.trafficlight.getIDList():
                lanes = traci.trafficlight.getControlledLanes(tls_id)
                lanes = list(dict.fromkeys(lanes))[:env.lanes_per_tls]
            for lane in lanes:
                tls_obs.extend([
                    min(traci.lane.getLastStepHaltingNumber(lane) / 50.0, 1.0),
                    min(traci.lane.getWaitingTime(lane) / 300.0, 1.0),
                    min(traci.lane.getLastStepVehicleNumber(lane) / 100.0, 1.0),
                    min(traci.lane.getLastStepMeanSpeed(lane) / 14.0, 1.0),
                ])
            while len(tls_obs) < env.lanes_per_tls * 4:
                tls_obs.append(0.0)
            obs.extend(tls_obs[:env.lanes_per_tls * 4])
        obs = np.array(obs, dtype=np.float32)

        if model:
            action, _ = model.predict(obs, deterministic=True)
        else:
            action = [np.random.randint(0, env.n_phases) for _ in env.tls_ids]

        for i, tls_id in enumerate(env.tls_ids):
            if tls_id in traci.trafficlight.getIDList():
                n_phases = len(traci.trafficlight.getAllProgramLogics(tls_id)[0].phases)
                traci.trafficlight.setPhase(tls_id, int(action[i]) % n_phases)

        for _ in range(5):
            traci.simulationStep()
        step += 1

        if step % 100 == 0:
            reward = sum(-traci.lane.getWaitingTime(l) for tls_id in env.tls_ids
                         if tls_id in traci.trafficlight.getIDList()
                         for l in set(traci.trafficlight.getControlledLanes(tls_id))) / 1000
            print(f"Step {step:>5}/{args.steps} | Reward: {reward:>7.2f}", end="\r")

    print(f"\nDone!")
    traci.close()


if __name__ == "__main__":
    main()
