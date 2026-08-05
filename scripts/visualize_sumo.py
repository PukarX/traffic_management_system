#!/usr/bin/env python3
"""
Run SUMO-GUI with the trained PPO model controlling traffic lights.
Visualizes the simulation directly in SUMO's GUI window.
"""
import os
import sys
import numpy as np
import traci
import sumolib
from stable_baselines3 import PPO

# Setup paths
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
os.environ["SUMO_HOME"] = "/opt/homebrew/lib/python3.14/site-packages/sumo"

# Configuration
NET_FILE = "data/kathmandu.net.xml"
ROUTE_FILE = "data/kathmandu.rou.xml"
MODEL_PATH = "results/models/ppo_kathmandu_final.zip"

# City TLS (10 main intersections)
CITY_TLS = [
    "cluster_10220974258_10220974259_10961297108",
    "cluster_10687893234_8901278187",
    "cluster_10870291012_3488685390",
    "cluster_10877670844_10960928355_10960928356",
    "cluster_11762568850_2516770472",
    "cluster_1791496023_2169463880",
    "cluster_1791496040_2169477231",
    "cluster_1835496556_2334339664_3489002112",
    "cluster_1835496746_6695085533",
    "cluster_1835496817_3493974276_6441599049",
]

# Observation space dimensions
N_TLS = len(CITY_TLS)
OBS_DIM = N_TLS * 4 * 4  # 4 lanes * 4 metrics per TLS

def get_observation():
    """Get observation from SUMO for all controlled TLS."""
    obs = []
    for tid in CITY_TLS:
        if tid not in traci.trafficlight.getIDList():
            obs.extend([0.0] * 16)
            continue
        lo = []
        controlled_lanes = list(dict.fromkeys(traci.trafficlight.getControlledLanes(tid)))
        for lane in controlled_lanes[:4]:
            lo.extend([
                traci.lane.getLastStepHaltingNumber(lane) / 50,
                traci.lane.getWaitingTime(lane) / 300,
                traci.lane.getLastStepVehicleNumber(lane) / 100,
                traci.lane.getLastStepMeanSpeed(lane) / 14
            ])
        while len(lo) < 16:
            lo.append(0.0)
        obs.extend(lo[:16])
    return np.array(obs, dtype=np.float32)

def main():
    # Load the trained model
    print("Loading model...")
    model = PPO.load(MODEL_PATH)
    print(f"Model loaded from {MODEL_PATH}")
    
    # Start SUMO-GUI
    sumo_cmd = [
        "sumo-gui",
        "-n", NET_FILE,
        "-r", ROUTE_FILE,
        "--tripinfo-output", "tripinfo.xml",
        "--no-step-log",
        "--waiting-time-memory", "1000",
        "--time-to-teleport", "-1",
        "--start",
    ]
    
    print("Starting SUMO-GUI...")
    print("Command:", " ".join(sumo_cmd))
    traci.start(sumo_cmd)
    
    print("\nSimulation running. Close the SUMO-GUI window to stop.")
    print("The PPO model is controlling the traffic lights in real-time.")
    
    try:
        step = 0
        while traci.simulation.getMinExpectedNumber() > 0:
            # Get observation
            obs = get_observation()
            
            # Get action from model
            action, _ = model.predict(obs, deterministic=True)
            
            # Apply actions to traffic lights
            for i, tid in enumerate(CITY_TLS):
                if tid in traci.trafficlight.getIDList():
                    current_phase = traci.trafficlight.getPhase(tid)
                    new_phase = int(action[i]) % 4
                    if new_phase != current_phase:
                        traci.trafficlight.setPhase(tid, new_phase)
            
            # Step simulation
            traci.simulationStep()
            step += 1
            
            # Print stats every 100 steps
            if step % 100 == 0:
                time = traci.simulation.getTime()
                n_vehicles = traci.simulation.getMinExpectedNumber()
                print(f"  Step {step:>5d} | Time: {time:>6.1f}s | Vehicles: {n_vehicles:>5d}", flush=True)
    
    except KeyboardInterrupt:
        print("\nStopping simulation...")
    finally:
        traci.close()
        print("Simulation stopped.")

if __name__ == "__main__":
    main()
