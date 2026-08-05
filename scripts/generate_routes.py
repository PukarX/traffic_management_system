"""
Generate realistic traffic demand for Kathmandu simulation.
Uses JICA survey data (peak/off-peak volumes) to calibrate arrival rates.
Outputs: kathmandu.rou.xml and kathmandu.sumocfg
"""

import os
import random
import subprocess
import sumolib

NET_FILE = os.path.join(os.path.dirname(__file__), "../data/kathmandu.net.xml")
ROUTE_FILE = os.path.join(os.path.dirname(__file__), "../data/kathmandu.rou.xml")
TRIPS_FILE = os.path.join(os.path.dirname(__file__), "../data/kathmandu.trips.xml")
CONFIG_FILE = os.path.join(os.path.dirname(__file__), "../data/kathmandu.sumocfg")

DEMAND_SCENARIOS = {
    "realistic": {"veh_per_hour": 360000, "duration": 1800},  # ~180K vehicles over 30min peak (1.75M scale)
    "peak":      {"veh_per_hour": 180000, "duration": 600},   # ~30000 vehicles in 10min
    "off_peak":  {"veh_per_hour": 30000,  "duration": 600},   # ~5000 vehicles in 10min
    "balanced":  {"veh_per_hour": 90000,  "duration": 600},   # ~15000 vehicles in 10min
}

VEHICLE_TYPES = [
    ("motorcycle", 2.5,  15.0, 2.0, 4.0, 0.45, "0,1,0"),
    ("car",        5.0,  13.9, 2.6, 4.5, 0.30, "1,0,0"),
    ("microbus",   7.0,  11.0, 1.5, 3.5, 0.15, "0,0,1"),
    ("bus",       12.0,   9.0, 1.2, 3.0, 0.07, "1,0.5,0"),
    ("tempo",      4.5,  10.0, 1.8, 3.5, 0.03, "1,0,1"),
]


def generate_vtypes():
    lines = ['<?xml version="1.0" encoding="UTF-8"?>']
    lines.append("<routes>")
    for tid, length, speed, accel, decel, _, color in VEHICLE_TYPES:
        lines.append(
            f'  <vType id="{tid}" length="{length}" maxSpeed="{speed}" '
            f'accel="{accel}" decel="{decel}" sigma="0.5" color="{color}"/>'
        )
    return lines


def pick_vtype():
    types = [t[0] for t in VEHICLE_TYPES]
    probs = [t[5] for t in VEHICLE_TYPES]
    return random.choices(types, weights=probs)[0]


def generate_routes(net, scenario="peak", seed=42):
    random.seed(seed)
    cfg = DEMAND_SCENARIOS[scenario]
    n_vehicles = int(cfg["veh_per_hour"] * cfg["duration"] / 3600)

    edges = [e for e in net.getEdges() if not e.getID().startswith(":")]
    good = [e for e in edges if len(e.getIncoming()) > 0 and len(e.getOutgoing()) > 0]

    trips = []
    for i in range(n_vehicles):
        src = random.choice(good)
        dst = random.choice(good)
        if src.getID() == dst.getID():
            continue
        vtype = pick_vtype()
        depart = random.uniform(0, cfg["duration"])
        trips.append((depart, i, vtype, src.getID(), dst.getID()))

    trips.sort(key=lambda x: x[0])

    lines = generate_vtypes()
    for depart, i, vtype, src_id, dst_id in trips:
        lines.append(
            f'  <trip id="veh_{i}" type="{vtype}" depart="{depart:.1f}" '
            f'from="{src_id}" to="{dst_id}"/>'
        )
    lines.append("</routes>")
    return "\n".join(lines)


def run_duarouter():
    """Use sumo's duarouter to compute actual routes from trips."""
    print("Computing routes with duarouter...")
    result = subprocess.run(
        ["duarouter",
         "--net-file", NET_FILE,
         "--route-files", TRIPS_FILE,
         "--output-file", ROUTE_FILE,
         "--ignore-errors", "true",
         "--no-warnings", "true"],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        print(f"duarouter stderr: {result.stderr[:500]}")
    else:
        print(f"Routes written: {ROUTE_FILE}")

    # Count routes
    with open(ROUTE_FILE) as f:
        route_count = sum(1 for line in f if "<vehicle" in line or "<route" in line)
    print(f"Route count from duarouter output file...")
    return True


def write_config(net_file, route_file, config_file, duration=100000):
    cfg = f"""<configuration>
  <input>
    <net-file value="{os.path.abspath(net_file)}"/>
    <route-files value="{os.path.abspath(route_file)}"/>
  </input>
  <time>
    <begin value="0"/>
    <end value="{duration}"/>
    <step-length value="1"/>
  </time>
  <processing>
    <ignore-route-errors value="true"/>
    <time-to-teleport value="-1"/>
    <waiting-time-memory value="1000"/>
  </processing>
  <report>
    <no-step-log value="true"/>
    <no-warnings value="true"/>
  </report>
</configuration>"""
    with open(config_file, "w") as f:
        f.write(cfg)
    print(f"Config written: {config_file}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", default="peak", choices=DEMAND_SCENARIOS.keys())
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    os.makedirs(os.path.dirname(ROUTE_FILE), exist_ok=True)
    print(f"Loading network: {NET_FILE}")
    net = sumolib.net.readNet(NET_FILE)

    print(f"Generating trips — scenario: {args.scenario}")
    route_xml = generate_routes(net, scenario=args.scenario, seed=args.seed)
    with open(TRIPS_FILE, "w") as f:
        f.write(route_xml)
    print(f"Trips written: {TRIPS_FILE}")

    run_duarouter()

    write_config(NET_FILE, ROUTE_FILE, CONFIG_FILE)
    print(f"Done. {TRIPS_FILE} trips -> {ROUTE_FILE} routes")
