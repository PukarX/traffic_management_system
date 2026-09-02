"""
Generate corridor-focused demand for Kathmandu.

The key insight: random-uniform demand spreads trips across 35K edges, so
the 12 corridor signals each see <1 vehicle per step on average — making all
policies equivalent.  This script biases O/D pairs so that ~70% of trips
*pass through* the corridor area, creating meaningful queues that the RL
agent can learn to manage.

Strategy:
  - Identify edges within ~800m of each corridor TLS node
  - Generate trips whose source OR destination is near the corridor
  - The remaining 30% are background (city-wide) trips for realism
  - Use the peak scenario (30K vehicles over 10 min = ~50 veh/s)

Usage:
    source venv/bin/activate
    python3 scripts/generate_corridor_demand.py
    # Writes data/kathmandu_corridor.rou.xml  (use this for retraining)
    # Also patches data/kathmandu.sumocfg to point at new route file

    # To retrain on new demand:
    python3 scripts/train_parallel.py \\
        --n-workers 4 \\
        --total-timesteps 200000 \\
        --features tgnn \\
        --save-dir results/models_corridor \\
        --route-file data/kathmandu_corridor.rou.xml
"""

import argparse
import math
import os
import random
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

NET_FILE    = os.path.join(ROOT, "data", "kathmandu.net.xml")
TRIPS_FILE  = os.path.join(ROOT, "data", "kathmandu_corridor.trips.xml")
ROUTE_FILE  = os.path.join(ROOT, "data", "kathmandu_corridor.rou.xml")

# Corridor TLS node IDs (from road_graph.json / env/sumo_env.py)
CORRIDOR_TLS = [
    '1825190201', '2168884088', '2168897190', '3486910243',
    '360715515', '6989026426', '7653770767',
    'cluster_10979986426_8651544309',
    'cluster_2168884076_360715521_5310844689',
    'cluster_2177065942_2177065949',
    'cluster_2177065994_2177065996',
    'cluster_3499457560_9078305977',
]

VEHICLE_TYPES = [
    # (id, length, maxSpeed, accel, decel, proportion, color)
    ("motorcycle", 2.5,  15.0, 2.0, 4.0, 0.45, "0,1,0"),
    ("car",        5.0,  13.9, 2.6, 4.5, 0.30, "1,0,0"),
    ("microbus",   7.0,  11.0, 1.5, 3.5, 0.15, "0,0,1"),
    ("bus",       12.0,   9.0, 1.2, 3.0, 0.07, "1,0.5,0"),
    ("tempo",      4.5,  10.0, 1.8, 3.5, 0.03, "1,0,1"),
]


def pick_vtype(rng):
    types = [t[0] for t in VEHICLE_TYPES]
    probs = [t[5] for t in VEHICLE_TYPES]
    return rng.choices(types, weights=probs)[0]


def dist(ax, ay, bx, by):
    return math.sqrt((ax - bx) ** 2 + (ay - by) ** 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-vehicles",  type=int,   default=30000,
                    help="Total vehicles (default 30000 ≈ 10-min peak)")
    ap.add_argument("--duration",    type=float, default=600,
                    help="Demand window in seconds (default 600 = 10 min)")
    ap.add_argument("--corridor-radius", type=float, default=800,
                    help="Metres around each TLS to consider 'corridor area' (default 800)")
    ap.add_argument("--corridor-bias",   type=float, default=0.70,
                    help="Fraction of trips with src or dst in corridor area (default 0.70)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--skip-duarouter", action="store_true",
                    help="Write trips only, skip duarouter (faster, for testing)")
    args = ap.parse_args()

    rng = random.Random(args.seed)

    print(f"Loading network: {NET_FILE}  (takes ~20 s)…")
    import sumolib
    net = sumolib.net.readNet(NET_FILE)

    # ── Find corridor TLS node coordinates ───────────────────────────────────
    corridor_coords = []
    for tls_id in CORRIDOR_TLS:
        node = net.getNode(tls_id)
        if node is None:
            # cluster nodes: try splitting on underscore
            parts = tls_id.replace("cluster_", "").split("_")
            for part in parts:
                node = net.getNode(part)
                if node is not None:
                    break
        if node is not None:
            corridor_coords.append(node.getCoord())
    print(f"Found {len(corridor_coords)}/{len(CORRIDOR_TLS)} corridor node positions")

    # ── Classify edges as corridor-adjacent vs background ────────────────────
    print("Classifying edges by proximity to corridor…")
    all_edges = [e for e in net.getEdges() if not e.getID().startswith(":")]
    routable  = [e for e in all_edges
                 if len(e.getIncoming()) > 0 and len(e.getOutgoing()) > 0]

    corridor_edges = []
    background_edges = []
    r = args.corridor_radius

    for edge in routable:
        shape = edge.getShape()
        # Use midpoint of edge
        mx = sum(p[0] for p in shape) / len(shape)
        my = sum(p[1] for p in shape) / len(shape)
        near = any(dist(mx, my, cx, cy) <= r for cx, cy in corridor_coords)
        (corridor_edges if near else background_edges).append(edge)

    print(f"  Corridor edges : {len(corridor_edges):>6}")
    print(f"  Background edges: {len(background_edges):>6}")
    print(f"  Total routable  : {len(routable):>6}")

    if not corridor_edges:
        print("ERROR: No edges found near corridor — check TLS IDs or increase --corridor-radius")
        sys.exit(1)

    # ── Generate trips ────────────────────────────────────────────────────────
    print(f"\nGenerating {args.n_vehicles} trips "
          f"({args.corridor_bias*100:.0f}% corridor-biased)…")

    n_corridor   = int(args.n_vehicles * args.corridor_bias)
    n_background = args.n_vehicles - n_corridor

    trips = []

    # Corridor trips: src OR dst (or both) near corridor
    for i in range(n_corridor):
        # Alternate: even=src in corridor, odd=dst in corridor
        if i % 3 == 0:
            src = rng.choice(corridor_edges)
            dst = rng.choice(routable)
        elif i % 3 == 1:
            src = rng.choice(routable)
            dst = rng.choice(corridor_edges)
        else:
            src = rng.choice(corridor_edges)
            dst = rng.choice(corridor_edges)
        if src.getID() == dst.getID():
            continue
        depart = rng.uniform(0, args.duration)
        trips.append((depart, i, pick_vtype(rng), src.getID(), dst.getID()))

    # Background trips: pure random (gives context traffic on rest of network)
    offset = n_corridor
    for j in range(n_background):
        src = rng.choice(routable)
        dst = rng.choice(routable)
        if src.getID() == dst.getID():
            continue
        depart = rng.uniform(0, args.duration)
        trips.append((depart, offset + j, pick_vtype(rng), src.getID(), dst.getID()))

    trips.sort(key=lambda x: x[0])
    print(f"Generated {len(trips)} trips after dedup")

    # ── Write trips XML ───────────────────────────────────────────────────────
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<routes>"]
    for tid, length, speed, accel, decel, _, color in VEHICLE_TYPES:
        lines.append(
            f'  <vType id="{tid}" length="{length}" maxSpeed="{speed}" '
            f'accel="{accel}" decel="{decel}" sigma="0.5" color="{color}"/>'
        )
    for depart, i, vtype, src_id, dst_id in trips:
        lines.append(
            f'  <trip id="veh_{i}" type="{vtype}" depart="{depart:.1f}" '
            f'from="{src_id}" to="{dst_id}"/>'
        )
    lines.append("</routes>")

    os.makedirs(os.path.dirname(TRIPS_FILE), exist_ok=True)
    with open(TRIPS_FILE, "w") as f:
        f.write("\n".join(lines))
    print(f"Trips written: {TRIPS_FILE}")

    if args.skip_duarouter:
        print("Skipping duarouter (--skip-duarouter). Use trips file directly.")
        return

    # ── Run duarouter ─────────────────────────────────────────────────────────
    print("\nComputing shortest-path routes with duarouter…")
    result = subprocess.run(
        ["duarouter",
         "--net-file",    NET_FILE,
         "--route-files", TRIPS_FILE,
         "--output-file", ROUTE_FILE,
         "--ignore-errors", "true",
         "--no-warnings",  "true"],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        print(f"duarouter error:\n{result.stderr[:800]}")
        sys.exit(1)

    # Count
    with open(ROUTE_FILE) as f:
        n_routes = sum(1 for line in f if "<vehicle" in line)
    print(f"Routes written: {ROUTE_FILE}  ({n_routes} vehicles)")

    print(f"""
╔══════════════════════════════════════════════════════════════╗
║  CORRIDOR DEMAND GENERATED                                    ║
╠══════════════════════════════════════════════════════════════╣
║  Route file: {ROUTE_FILE:<47}║
║  Vehicles  : {n_routes:<47}║
║  Bias      : {args.corridor_bias*100:.0f}% of trips pass through corridor area{' '*(15)}║
╠══════════════════════════════════════════════════════════════╣
║  NEXT STEP — retrain on Colab:                                ║
║                                                               ║
║  python3 scripts/train_parallel.py \\                         ║
║      --n-workers 4 \\                                         ║
║      --features tgnn \\                                       ║
║      --total-timesteps 200000 \\                              ║
║      --save-dir results/models_corridor                       ║
║                                                               ║
║  (takes ~2–3 hrs on Colab CPU)                               ║
╚══════════════════════════════════════════════════════════════╝
""")


if __name__ == "__main__":
    main()
