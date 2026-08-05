"""
Enhanced FYP Demo: Shows live vehicle counts, traffic stats, and RL control.
Usage:
  # GUI mode (needs XQuartz):
  Terminal 1: DISPLAY=:0 sumo-gui -c data/kathmandu.sumocfg --remote-port 54010
  Terminal 2: python3 scripts/demo_enhanced.py --port 54010 --model results/models/ppo_kathmandu_final.zip

  # Headless mode (just terminal, always works):
  python3 scripts/demo_enhanced.py --model results/models/ppo_kathmandu_final.zip
"""

import os, sys, time, argparse, subprocess, numpy as np, traci
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import KathmanduTrafficEnv, CONFIG_FILE


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--steps", type=int, default=3600)
    args = parser.parse_args()

    model = None
    if args.model and os.path.exists(args.model):
        from stable_baselines3 import PPO
        model = PPO.load(args.model)

    env = KathmanduTrafficEnv(tls_ids=None)
    env.close()

    if args.port:
        traci.init(args.port)
    else:
        port = 54005
        sumo_cmd = ["sumo", "-c", CONFIG_FILE, "--remote-port", str(port),
                    "--no-step-log", "--time-to-teleport", "-1",
                    "--waiting-time-memory", "1000", "--no-warnings", "true", "--seed", "42"]
        subprocess.Popen(sumo_cmd)
        for attempt in range(60):
            time.sleep(0.5)
            try:
                traci.init(port)
                args.port = port
                break
            except Exception:
                if attempt == 59:
                    return
    print("=" * 70)
    print("KATHMANDU SMART TRAFFIC — RL AGENT DEMO")
    print("=" * 70)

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

        if step % 50 == 0:
            vehicles = traci.vehicle.getIDList()
            total_vehicles = len(vehicles)

            counts = {"motorcycle": 0, "car": 0, "microbus": 0, "bus": 0, "tempo": 0}
            for v_id in vehicles:
                try:
                    vtype = traci.vehicle.getTypeID(v_id)
                    counts[vtype] = counts.get(vtype, 0) + 1
                except:
                    pass

            total_wait = sum(-traci.lane.getWaitingTime(l) for tls_id in env.tls_ids
                             if tls_id in traci.trafficlight.getIDList()
                             for l in set(traci.trafficlight.getControlledLanes(tls_id)))
            arrived = traci.simulation.getArrivedNumber()
            departed = traci.simulation.getDepartedNumber()
            running = traci.simulation.getMinExpectedNumber()
            mean_speed = 0.0
            if vehicles:
                try:
                    speeds = [traci.vehicle.getSpeed(v) for v in vehicles[:100]]
                    mean_speed = sum(speeds) / len(speeds) if speeds else 0.0
                except:
                    pass

            print(f"\n{'='*70}")
            print(f"  Time: {traci.simulation.getTime():>5.0f}s  |  Step: {step:>4}/{args.steps}")
            print(f"{'='*70}")
            print(f"  {'Type':<15} {'Count':>6} {'Color'}")
            print(f"  {'─'*30}")
            print(f"  {'Motorcycle':<15} {counts['motorcycle']:>6}   {'🟢':<8}")
            print(f"  {'Car':<15} {counts['car']:>6}   {'🔴':<8}")
            print(f"  {'Microbus':<15} {counts['microbus']:>6}   {'🔵':<8}")
            print(f"  {'Bus':<15} {counts['bus']:>6}   {'🟠':<8}")
            print(f"  {'Tempo':<15} {counts['tempo']:>6}   {'🟣':<8}")
            print(f"  {'─'*30}")
            print(f"  {'TOTAL ON ROAD':<15} {total_vehicles:>6}")
            print(f"  {'Arrived':<15} {arrived:>6}")
            print(f"  {'Departed':<15} {departed:>6}")
            print(f"  {'Still expected':<15} {running:>6}")
            print(f"  {'Mean speed':<15} {mean_speed:>6.1f} m/s")
            print(f"  {'Avg wait time':<15} {total_wait/1000:>6.1f}s")
            print(f"{'='*70}")

    print(f"\nDemo complete: {step} steps simulated")
    traci.close()


if __name__ == "__main__":
    main()
