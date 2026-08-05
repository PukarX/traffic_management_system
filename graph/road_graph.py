"""Static road-network graph over the controlled traffic signals.

Design rationale (Phase 3 of the TGNN+PPO upgrade)
--------------------------------------------------
* Nodes are **controlled approach lane-groups** (``lanes_per_tls`` lanes per
  controlled TLS), NOT whole intersections. Traffic flow is lane-level: two
  lanes of the same approach can be queued while the parallel lane is free, and
  the only way a GNN can reason about within-junction conflicts is by seeing
  the individual approaches. This mirrors the lane/approach-node design used by
  STMARL (Wang et al., IEEE TMC 2022) and MGMQ (TR-C 2024).

* Edges come from two sources:
    1. **Intra-TLS (conflict/coordination)**: a bidirectional clique between
       the lane-groups of the same signal. The approaches of one junction share
       a green-time budget, so the encoder must see them together.
    2. **Inter-TLS (traffic connectivity)**: a directed edge ``A -> B`` exists
       when vehicles leaving approach A can, after traversing the downstream
       road, join approach B of another controlled signal. Built by walking
       SUMO's lane-connection graph (``sumolib`` ``Connection`` objects),
       stopping at the first controlled approach reached (1-junction neighbors
       — the natural coordination scale for signal control).

* Edge attributes (length, downstream speed, lane count) are computed but kept
  separate from the node-feature layout: the GNN consumes ``edge_index`` as a
  static buffer, and the dynamic state is delivered via the observation space.

* The node ordering here is the SINGLE SOURCE OF TRUTH for the observation
  layout. ``resolve_node_lanes()`` must be reused by the environment so the
  flat observation always has node i == node_lanes[i].
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import sumolib

# Sentinel for a lane slot that does not exist in the network (a TLS with fewer
# controlled lanes than ``lanes_per_tls``). The env emits a zero feature vector
# for it and the graph gives it no edges.
MISSING_LANE = ""


@dataclass
class RoadGraph:
    """Static graph artifact shared by the env (node order) and the TGNN
    feature extractor (edge_index / edge_attr)."""

    tls_ids: List[str]
    # One node per (tls_id, lane_id) pair, in flat observation order.
    # A missing lane is stored as MISSING_LANE.
    node_lanes: List[Tuple[str, str]]
    # (from, to) node-index pairs (both directions for undirected edges).
    edge_index: List[Tuple[int, int]] = field(default_factory=list)
    # Per-edge attribute rows, same length as edge_index.
    # Rows: [path_length_m, downstream_speed_ms, downstream_lane_count].
    edge_attr: List[List[float]] = field(default_factory=list)
    # Number of lane-group nodes per TLS (fixed observation layout).
    lanes_per_tls: int = 4

    @property
    def n_nodes(self) -> int:
        return len(self.node_lanes)

    def to_dict(self) -> Dict:
        return {
            "tls_ids": self.tls_ids,
            "lanes_per_tls": self.lanes_per_tls,
            "node_lanes": [[t, l] for (t, l) in self.node_lanes],
            "edge_index": [list(e) for e in self.edge_index],
            "edge_attr": self.edge_attr,
        }

    @classmethod
    def from_dict(cls, d: Dict) -> "RoadGraph":
        return cls(
            tls_ids=list(d["tls_ids"]),
            lanes_per_tls=int(d.get("lanes_per_tls", 4)),
            node_lanes=[(t, l) for (t, l) in d["node_lanes"]],
            edge_index=[(f, t) for (f, t) in d["edge_index"]],
            edge_attr=[list(r) for r in d.get("edge_attr", [])],
        )


def resolve_node_lanes(tls_ids: List[str], net: Optional[sumolib.net.Net] = None,
                       lanes_per_tls: int = 4) -> List[Tuple[str, str]]:
    """Resolve the flat node ordering ``(tls_id, lane_id)`` for the controlled
    signals. Mirrors the environment's historical ``lanes[:4]`` selection so the
    observation layout is preserved across the codebase.

    The first ``lanes_per_tls`` DISTINCT controlled approach lanes of each TLS
    become its lane-group nodes; a TLS with fewer controlled lanes is padded
    with MISSING_LANE slots (features stay zero, no edges attach).
    """
    if net is None:
        raise ValueError("net must be provided (or pre-resolved nodes passed)")
    tl_map = {tl.getID(): tl for tl in net.getTrafficLights()}
    nodes: List[Tuple[str, str]] = []
    for tls_id in tls_ids:
        tl = tl_map.get(tls_id)
        approach: List[str] = []
        if tl is not None:
            # getLinks(): dict signal-index -> list of [incoming, outgoing, idx].
            for groups in tl.getLinks().values():
                for group in groups:
                    approach.append(group[0].getID())
            approach = list(dict.fromkeys(approach))[:lanes_per_tls]
        for k in range(lanes_per_tls):
            nodes.append((tls_id, approach[k] if k < len(approach) else MISSING_LANE))
    return nodes


def _lane_map(net: sumolib.net.Net) -> Dict[str, object]:
    """sumolib has no Net.getLanes(); lanes live on edges."""
    out: Dict[str, object] = {}
    for edge in net.getEdges():
        for lane in edge.getLanes():
            out[lane.getID()] = lane
    return out


def _tls_neighbours(net: sumolib.net.Net, controlled: List[str],
                    max_hops: int = 40) -> Dict[str, set]:
    """Nearest-signal adjacency over the city network.

    For each controlled signal, BFS through **non-signalised** junctions and
    record the first signal reached in every direction. ANY signal (controlled
    or not) is a BFS blocker, so the result is true road adjacency: ``A ~ B``
    means B is the nearest signalised intersection reachable from A along a
    stretch of road with no signal in between. This is the STMARL-style
    coordination scale (1-2 intersections apart), not city-wide reachability.

    Only pairs among ``controlled`` are returned.
    """
    all_tls = {tl.getID() for tl in net.getTrafficLights()}
    controlled_set = set(controlled)
    node_map = {n.getID(): n for n in net.getNodes()}
    adj: Dict[str, set] = {c: set() for c in controlled}

    for a in controlled:
        frontier = [a]
        visited = {a}
        depth = 0
        while frontier and depth < max_hops:
            nxt = []
            for j in frontier:
                node = node_map.get(j)
                if node is None:
                    continue
                for e in list(node.getOutgoing()) + list(node.getIncoming()):
                    nb = (e.getToNode().getID()
                          if e.getFromNode().getID() == j
                          else e.getFromNode().getID())
                    if nb in visited:
                        continue
                    visited.add(nb)
                    if nb in all_tls:
                        if nb in controlled_set and nb != a:
                            adj[a].add(nb)
                    else:
                        nxt.append(nb)
            frontier = nxt
            depth += 1
    return adj


def _bfs_lane_path(lanes: Dict[str, object], src_lane: str,
                   targets: set, blockers: set,
                   max_hops: int) -> Optional[Tuple[str, float]]:
    """Shortest lane-connection walk from ``src_lane`` to any lane in
    ``targets``. ``blockers`` (approach lanes of OTHER signals) are not
    traversed, so the walk matches the nearest-neighbour TLS adjacency: it
    stops at the first signal reached in that direction. Returns
    ``(target_lane_id, path_length_m)`` or None."""
    frontier = [(src_lane, 0.0)]
    visited = {src_lane}
    for _ in range(max_hops):
        next_frontier = []
        for cur_id, length in frontier:
            lane = lanes.get(cur_id)
            if lane is None:
                continue
            for conn in lane.getOutgoing():
                to_obj = conn.getToLane()
                if to_obj is None:
                    continue
                to_id = to_obj.getID()
                if to_id in visited:
                    continue
                visited.add(to_id)
                step_len = length + to_obj.getLength()
                if to_id in targets:
                    return to_id, step_len
                if to_id in blockers:
                    continue  # arrived at another signal: do not cross it
                next_frontier.append((to_id, step_len))
        frontier = next_frontier
        if not frontier:
            break
    return None


def build_edges(net: sumolib.net.Net, node_lanes: List[Tuple[str, str]],
                lanes_per_tls: int = 4,
                max_hops: int = 60) -> Tuple[List[Tuple[int, int]], List[List[float]]]:
    """Build the directed edge set over the node lanes.

    * Intra-TLS: bidirectional clique over the lane-groups of each signal.
    * Inter-TLS: directed lane-level connectivity between nearest-signal pairs
      (``_tls_neighbours``) — for each ``A -> B`` pair, walk SUMO lane
      connections from every controlled approach lane of A to the approach
      lanes of B (B's other-signal neighbours are pass-through, so the walk
      follows the same "no signal in between" rule as the TLS adjacency).

    Edge attributes:
        [path_length_m, downstream_speed_ms, downstream_lane_count]
    where ``downstream_*`` describe the road entered after the downstream
    junction. Intra-TLS edges get a zero attribute row (their semantics are
    "same junction", which the identity of the endpoint lanes already conveys).
    """
    node_set = {lane: i for i, (_, lane) in enumerate(node_lanes) if lane != MISSING_LANE}
    node_tls: Dict[int, str] = {i: tls for i, (tls, _) in enumerate(node_lanes)}
    tls_order = list(dict.fromkeys(t for t, _ in node_lanes))

    lanes = _lane_map(net)

    # Approach lanes of ALL signals in the city: inter-TLS walks must stop at
    # the first signal in each direction (nearest-neighbour semantics).
    signal_lanes = set()
    for tl in net.getTrafficLights():
        for groups in tl.getLinks().values():
            for group in groups:
                signal_lanes.add(group[0].getID())

    # node indices of each TLS's lane-group nodes (for intra clique + targets)
    tls_nodes: Dict[str, List[int]] = {}
    for i, (tls, _) in enumerate(node_lanes):
        tls_nodes.setdefault(tls, []).append(i)

    edges: List[Tuple[int, int]] = []
    attrs: List[List[float]] = []
    seen: set = set()

    def _add_edge(frm: int, to: int, attr: List[float]) -> None:
        if frm == to:
            return
        key = (frm, to)
        if key in seen:
            return
        seen.add(key)
        edges.append((frm, to))
        attrs.append(attr)

    # 1. Intra-TLS cliques.
    for tls_id in tls_order:
        members = tls_nodes[tls_id]
        for a in members:
            for b in members:
                if a != b:
                    _add_edge(a, b, [0.0, 0.0, 0.0])

    # 2. Inter-TLS connectivity between nearest-signal neighbours.
    adj = _tls_neighbours(net, tls_order)
    for a, nbrs in adj.items():
        for b in sorted(nbrs):
            if b not in tls_nodes:
                continue
            b_targets = {node_lanes[i][1] for i in tls_nodes[b]
                         if node_lanes[i][1] != MISSING_LANE}
            if not b_targets:
                continue
            for src_idx in tls_nodes[a]:
                lane_id = node_lanes[src_idx][1]
                if lane_id == MISSING_LANE:
                    continue
                blockers = signal_lanes - b_targets
                path = _bfs_lane_path(lanes, lane_id, b_targets, blockers, max_hops)
                if path is None:
                    continue
                to_lane_id, length = path
                to_idx = node_set[to_lane_id]
                if to_idx == src_idx or node_tls[to_idx] == node_tls[src_idx]:
                    continue
                down = _downstream_attr(net, lanes, lanes.get(to_lane_id), length)
                _add_edge(src_idx, to_idx, down)

    return edges, attrs


def _downstream_attr(net: sumolib.net.Net, lanes: Dict[str, object],
                     to_lane: Optional[object], path_length: float) -> List[float]:
    """Attribute row for an inter-TLS edge: path length plus the road
    characteristics of the downstream approach (speed, lane count)."""
    if to_lane is None:
        return [float(path_length), 0.0, 0.0]
    edge = getattr(to_lane, "getEdge", lambda: None)()
    speed = float(edge.getSpeed() if edge is not None else 0.0)
    n_lanes = int(edge.getLaneNumber()) if edge is not None else 0
    return [float(path_length), speed, float(n_lanes)]


def build_graph(net: sumolib.net.Net, tls_ids: List[str],
                lanes_per_tls: int = 4) -> RoadGraph:
    """Build a RoadGraph from a parsed sumolib network (phase 3 entry point)."""
    node_lanes = resolve_node_lanes(tls_ids, net=net, lanes_per_tls=lanes_per_tls)
    edges, attrs = build_edges(net, node_lanes, lanes_per_tls=lanes_per_tls)
    return RoadGraph(
        tls_ids=list(tls_ids),
        lanes_per_tls=lanes_per_tls,
        node_lanes=node_lanes,
        edge_index=edges,
        edge_attr=attrs,
    )


def save_graph(graph: RoadGraph, path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(graph.to_dict(), f, indent=1)


def load_graph(path: str) -> RoadGraph:
    with open(path) as f:
        return RoadGraph.from_dict(json.load(f))
