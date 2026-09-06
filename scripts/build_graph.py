"""One-shot builder for the static road graph (Phase 3).

Usage:
    python3 scripts/build_graph.py [--out results/road_graph.json] [--lanes 4]

Parses the 322MB network ONCE with sumolib, resolves the controlled lane-group
nodes, computes traffic-connectivity edges (intra-TLS cliques + inter-TLS SUMO
connection walks), and caches the artifact. The environment and the TGNN
feature extractor load this cache instead of re-parsing the network.

Expected outputs:
    results/road_graph.json  -- RoadGraph.to_dict() (node order, edges, attrs)
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from env.sumo_env import LEGACY_CORRIDOR_TLS as CORRIDOR_TLS, NET_FILE  # noqa: E402
from graph.road_graph import (build_graph, load_graph, save_graph)  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = os.path.join(ROOT, "results/road_graph.json")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=DEFAULT_OUT)
    ap.add_argument("--lanes", type=int, default=4)
    args = ap.parse_args()

    print(f"parsing {NET_FILE} (one-time, ~30-60s)...")
    t0 = time.time()
    import sumolib
    net = sumolib.net.readNet(NET_FILE, withConnections=True)
    print(f"net parsed in {time.time() - t0:.1f}s; {len(net.getEdges())} edges, "
          f"{len(net.getTrafficLights())} traffic lights")

    graph = build_graph(net, tls_ids=CORRIDOR_TLS, lanes_per_tls=args.lanes)
    save_graph(graph, args.out)

    missing = sum(1 for _, lane in graph.node_lanes if lane == "")
    print(f"nodes: {graph.n_nodes} ({graph.lanes_per_tls} lanes x "
          f"{len(graph.tls_ids)} TLS; {missing} missing slots)")
    print(f"edges: {len(graph.edge_index)} directed")
    inter = sum(1 for a in graph.edge_attr if a[1] != 0.0 or a[2] != 0.0)
    print(f"  inter-TLS (road) edges: {inter}; intra-TLS (clique) edges: "
          f"{len(graph.edge_index) - inter}")
    print(f"edge_attr sample (first 3): {graph.edge_attr[:3]}")
    print(f"saved -> {args.out}")


if __name__ == "__main__":
    main()
