"""
FYP Demo: Focus on a single busy intersection with RL-controlled traffic light.
Shows clear vehicle flow with counts by type.
"""

import os, sys, time, argparse, subprocess, random, numpy as np, traci
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import SUMO_HOME, NET_FILE

INTERSECTION_ID = "cluster_10886069986_9268104247"


def find_intersection_edges(net, tls_id):
    """Get the connected edges for a traffic light."""
    tl = net.getTL(tls_id)
    controlled = set()
    for link in tl.getLinks():
        controlled.add(link[0].getID())
        controlled.add(link[1].getID())
    return list(controlled)


def build_route_file(edges, n_vehicles=100, duration=3600):
    """Generate routes within a connected set of edges."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<routes>"]
    lines.append('  <vType id="motorcycle" length="2.5" maxSpeed="15.0" accel="2.0" decel="4.5" sigma="0.5" color="0,1,0"/>')
    lines.append('  <vType id="car" length="5.0" maxSpeed="13.9" accel="2.6" decel="4.5" sigma="0.5" color="1,0,0"/>')
    lines.append('  <vType id="microbus" length="7.0" maxSpeed="11.0" accel="1.5" decel="3.5" sigma="0.5" color="0,0,1"/>')
    lines.append('  <vType id="bus" length="12.0" maxSpeed="9.0" accel="1.2" decel="3.0" sigma="0.5" color="1,0.5,0"/>')
    lines.append('  <vType id="tempo" length="4.5" maxSpeed="10.0" accel="1.8" decel="3.5" sigma="0.5" color="1,0,1"/>')

    types = ["motorcycle", "car", "microbus", "bus", "tempo"]
    probs = [0.45, 0.30, 0.15, 0.07, 0.03]

    for i in range(n_vehicles):
        src = random.choice(edges)
        dst = random.choice(edges)
        if src == dst:
            continue
        vtype = random.choices(types, weights=probs)[0]
        depart = random.uniform(0, duration)
        lines.append(
            f'  <vehicle id="v_{i}" type="{vtype}" depart="{depart:.1f}">'
            f'<route edges="{src} {dst}"/></vehicle>'
        )
    lines.append("</routes>")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=None)
    parser.add_argument("--steps", type=int, default=3600)
    parser.add_argument("--gui", action="store_true", help="Open SUMO GUI")
    args = parser.parse_args()

    model = None
    if args.model and os.path.exists(args.model):
        from stable_baselines3 import PPO
        model = PPO.load(args.model)

    net = sumolib.net.readNet(NET_FILE)
    edges = find_intersection_edges(net, INTERSECTION_ID)
    print(f"Intersection {INTERSECTION_ID}: {len(edges)} connected edges")

    route_xml = build_route_file(edges, n_vehicles=50, duration=600)
    route_file = "/tmp/demo_int.rou.xml"
    with open(route_file, "w") as f:
        f.write(route_xml)

    binary = "sumo-gui" if args.gui else "sumo"
    port = 54020

    sumo_env = os.environ.copy()
    if args.gui:
        subprocess.run(["open", "-a", "XQuartz"], capture_output=True)
        sumo_env["DISPLAY"] = ":0"
        time.sleep(1)

    sumo_cmd = [binary, "-c", "data/kathmandu.sumocfg", "--route-files", route_file,
                "--remote-port", str(port), "--no-step-log", "--no-warnings", "true",
                "--time-to-teleport", "-1", "--seed", "42", "--end", "600"]
    proc = subprocess.Popen(sumo_cmd, env=sumo_env)

    for attempt in range(60):
        time.sleep(0.5)
        try:
            traci.init(port)
            break
        except Exception:
            if attempt == 59:
                proc.kill()
                return

    print(f"Intersection: {INTERSECTION_ID}")
    print(f"RL controlling traffic light | {args.steps} steps")
    print("=" * 55)

    step = 0
    while step < args.steps:
        # Read observation (just this TLS)
        tls_id = INTERSECTION_ID
        tls_ids = [tls_id]

        obs = []
        if tls_id in traci.trafficlight.getIDList():
            lanes = traci.trafficlight.getControlledLanes(tls_id)
            lanes = list(dict.fromkeys(lanes))[:4]
        else:
            lanes = []
        for lane in lanes:
            obs.extend([
                min(traci.lane.getLastStepHaltingNumber(lane) / 10.0, 1.0),
                min(traci.lane.getWaitingTime(lane) / 100.0, 1.0),
                min(traci.lane.getLastStepVehicleNumber(lane) / 20.0, 1.0),
                min(traci.lane.getLastStepMeanSpeed(lane) / 14.0, 1.0),
            ])
        while len(obs) < 16:
            obs.append(0.0)
        obs = np.array(obs[:16], dtype=np.float32)

        if model:
            action, _ = model.predict(obs, deterministic=True)
        else:
            action = [np.random.randint(0, 4)]

        if tls_id in traci.trafficlight.getIDList():
            n_phases = len(traci.trafficlight.getAllProgramLogics(tls_id)[0].phases)
            traci.trafficlight.setPhase(tls_id, int(action[0]) % n_phases)

        for _ in range(5):
            traci.simulationStep()
        step += 1

        if step % 50 == 0:
            vehicles = traci.vehicle.getIDList()
            counts = {"motorcycle": 0, "car": 0, "microbus": 0, "bus": 0, "tempo": 0}
            for v_id in vehicles:
                try:
                    counts[traci.vehicle.getTypeID(v_id)] += 1
                except:
                    pass
            total = sum(counts.values())
            wait = 0
            for lane in set(traci.trafficlight.getControlledLanes(tls_id)):
                wait += traci.lane.getWaitingTime(lane)

            print(f" Step {step:>4} | Vehicles: {total:>3} | "
                  f"Motorcycle:{counts['motorcycle']} Car:{counts['car']} "
                  f"Bus:{counts['bus']} | Wait:{wait:.0f}s  ", end="\r")

    print(f"\nDone! {step} steps simulated.")
    traci.close()
    proc.kill()


if __name__ == "__main__":
    import sumolib
    main()
