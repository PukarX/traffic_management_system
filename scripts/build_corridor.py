"""
Phase 0 — lock the Jadibuti -> Tripureshwor demo corridor.

Scans the real SUMO network for the traffic signals nearest to the six named
chowks, extracts everything the adaptive-signal demo needs (green-phase indices,
the lanes each green phase serves, valid injection routes for the per-junction
inflow slider), and writes it to ``data/corridor.json``.

Run:
    venv/bin/python scripts/build_corridor.py
    venv/bin/python scripts/build_corridor.py --max-dist 900 --with-jadibuti

Notes
-----
* Two chowk pairs (Jadibuti/Tinkune and Thapathali/Tripureshwor) sit either side
  of a single signalised junction in this OSM extract.  The greedy-unique pass
  gives the nearer label that shared node and pushes the other label to its
  next-nearest distinct signal; if none is within ``--max-dist`` the label is
  reported as ``merged_with`` its neighbour and the corridor ends up with fewer
  than six lights.  Both outcomes are valid per the plan ("snap to nearest,
  merge if needed").
* "green phase" matches the runtime test in demo_web.py: state contains 'g'/'G'.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from env.sumo_env import NET_FILE  # noqa: E402  (also sets SUMO_HOME)

import sumolib  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Corridor order, east -> west, with approximate WGS84 centres of each chowk.
# Jadibuti and Tinkune straddle a single signalised node in this OSM extract, so
# the default corridor folds Jadibuti into the Tinkune node (every remaining
# label then lands <=455 m from its real chowk).  Pass --with-jadibuti to force a
# separate Jadibuti signal (pushes the Tinkune label ~650 m off — not recommended).
ALL_TARGETS: list[tuple[str, float, float]] = [
    # Ring Rd, ~250 m SE of Tinkune — user-supplied GPS point P1, signal added
    # by scripts/patch_net_tls.py (node 9992835108).
    ("Ring Rd East (P1)",   85.34900, 27.68383),
    ("Jadibuti",            85.3486,  27.6790),
    # Tinkune & New Baneshwor signals are synthesised by scripts/patch_net_tls.py
    # (OSM leaves both unsignalised); these coords sit on those arterial nodes.
    ("Tinkune",             85.34709, 27.68563),   # Ring Rd x airport road
    ("New Baneshwor Chowk", 85.33555, 27.68825),   # Madan Bhandari Rd x Shankhamul Marga
                                                   # (joined-signal cluster at the chowk)
    ("Maitighar",           85.3210,  27.6935),
    # ~50 m N of the Maitighar signal — user GPS point P5 (node 10901289775).
    ("Maitighar North (P5)", 85.32017, 27.69475),
    # ~450 m S of the Maitighar–Thapathali line — user GPS point P6
    # (cluster_13459728134_13459728233_13459728246_13459728254_#5more).
    ("Thapathali South (P6)", 85.31769, 27.69072),
    # Pinned to the exact positions of the signals the corridor has always used,
    # so inserting P5/P6 above can't pull the greedy snap onto a different node.
    ("Thapathali",          85.314098, 27.69377),   # cluster_103589515_..._#7more
    ("Tripureshwor",        85.313388, 27.698174),  # cluster_11274549679_2741635605
]


def _haversine(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6_371_000.0
    p = math.pi / 180.0
    a = (
        math.sin((lat2 - lat1) * p / 2) ** 2
        + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin((lon2 - lon1) * p / 2) ** 2
    )
    return 2 * r * math.asin(math.sqrt(a))


def _is_green(state: str) -> bool:
    return any(c in "gG" for c in state)


def _lane_bearing(lane) -> float | None:
    """Compass bearing (0=N, 90=E) a vehicle travels along this lane's last segment."""
    try:
        shape = lane.getShape()
    except Exception:
        return None
    if not shape or len(shape) < 2:
        return None
    (x1, y1), (x2, y2) = shape[-2], shape[-1]  # SUMO: x=easting, y=northing
    if x1 == x2 and y1 == y2:
        return None
    return math.degrees(math.atan2(x2 - x1, y2 - y1)) % 360.0


def _axis_of(bearing: float) -> str:
    """'EW' if travel runs roughly east-west, else 'NS'."""
    b = bearing % 180.0
    return "EW" if 45.0 <= b <= 135.0 else "NS"


def _is_yellow(state: str) -> bool:
    return ("y" in state or "Y" in state) and not _is_green(state)


def _collect_signals(net) -> list[dict]:
    """Every usable signalised junction: geo position + first program's phases."""
    out = []
    for tl in net.getTrafficLights():
        tid = tl.getID()
        progs = tl.getPrograms()
        if not progs:
            continue
        phases = next(iter(progs.values())).getPhases()
        states = [ph.state for ph in phases]
        green_idx = [i for i, s in enumerate(states) if _is_green(s)]
        if not green_idx:
            continue
        # Skip programs where *every character of every phase* is green — a bad
        # netconvert auto-join of co-located OSM "traffic_signals" nodes, with no
        # red anywhere and nothing to actuate. (A normal signal with a permanent
        # free-flow slip lane still has 'r'/'y' on its other movements.)
        if all(set(s) <= {"g", "G"} for s in states):
            continue

        conns = list(tl.getConnections())

        try:
            node = net.getNode(tid)
        except Exception:
            node = None
        if node is not None:
            x, y = node.getCoord()
        else:
            # A joined TLS (e.g. netconvert fusing the ring of signal nodes at
            # New Baneshwor chowk) has no junction node — locate it at the
            # centroid of the lanes it controls.
            pts = []
            for conn in conns:
                try:
                    pts.append(conn[0].getShape()[-1])
                except Exception:
                    pass
            if not pts:
                continue
            x = sum(p[0] for p in pts) / len(pts)
            y = sum(p[1] for p in pts) / len(pts)
        lon, lat = net.convertXY2LonLat(x, y)

        # linkNo -> (approach edge, through edge) and linkNo -> approach bearing
        link_edges: dict[int, tuple[str, str]] = {}
        link_bearing: dict[int, float] = {}
        for from_lane, to_lane, link_no in conns:
            try:
                link_edges[link_no] = (
                    from_lane.getEdge().getID(),
                    to_lane.getEdge().getID(),
                )
            except Exception:
                pass
            b = _lane_bearing(from_lane)
            if b is not None:
                link_bearing[link_no] = b

        out.append(
            dict(
                tls_id=tid,
                lon=lon,
                lat=lat,
                states=states,
                green_idx=green_idx,
                link_edges=link_edges,
                link_bearing=link_bearing,
            )
        )
    return out


def _greedy_unique(signals: list[dict], max_dist: float,
                   targets: list[tuple[str, float, float]]):
    """Assign each target its nearest still-unused signal within max_dist."""
    used: set[str] = set()
    assignment = []
    for name, tlon, tlat in targets:
        ranked = sorted(
            signals, key=lambda s: _haversine(tlon, tlat, s["lon"], s["lat"])
        )
        nearest = ranked[0]
        nearest_d = _haversine(tlon, tlat, nearest["lon"], nearest["lat"])

        chosen = None
        chosen_d = 0.0
        for s in ranked:
            if s["tls_id"] in used:
                continue
            d = _haversine(tlon, tlat, s["lon"], s["lat"])
            if d > max_dist:
                break
            chosen = s
            chosen_d = d
            break

        if chosen is None:
            assignment.append(
                dict(
                    name=name,
                    merged_with=nearest["tls_id"],
                    nearest_id=nearest["tls_id"],
                    nearest_dist_m=round(nearest_d),
                )
            )
            continue

        used.add(chosen["tls_id"])
        assignment.append(
            dict(
                name=name,
                signal=chosen,
                dist_m=round(chosen_d),
                nearest_id=nearest["tls_id"],
                nearest_dist_m=round(nearest_d),
                snapped=(chosen["tls_id"] != nearest["tls_id"]),
            )
        )
    return assignment


def _junction_record(idx: int, name: str, sig: dict, dist_m: int, snapped: bool,
                     net) -> dict:
    states = sig["states"]
    green_idx = sig["green_idx"]
    link_edges = sig["link_edges"]
    link_bearing = sig.get("link_bearing", {})

    # For each green phase: which links show g/G, hence which approach edges it
    # serves, and whether that movement runs along the corridor (EW) or crosses
    # it (NS) — a majority vote over the served approaches' bearings.
    phase_lane_groups: dict[str, list[str]] = {}
    phase_through: dict[str, list[list[str]]] = {}
    phase_axis: dict[str, str] = {}
    for gi in green_idx:
        s = states[gi]
        appr, thru = [], []
        ew = ns = 0
        for link_no, ch in enumerate(s):
            if ch in "gG" and link_no in link_edges:
                a, t = link_edges[link_no]
                appr.append(a)
                thru.append([a, t])
                b = link_bearing.get(link_no)
                if b is not None:
                    if _axis_of(b) == "EW":
                        ew += 1
                    else:
                        ns += 1
        phase_lane_groups[str(gi)] = sorted(set(appr))
        phase_through[str(gi)] = thru
        phase_axis[str(gi)] = "EW" if ew >= ns else "NS"

    corridor_phases = [gi for gi in green_idx if phase_axis[str(gi)] == "EW"]

    # Yellow phase that follows each green phase (for clean green->yellow->green).
    yellow_after: dict[str, int] = {}
    for gi in green_idx:
        nxt = (gi + 1) % len(states)
        if _is_yellow(states[nxt]):
            yellow_after[str(gi)] = nxt

    # Injection routes: one [approach, through] edge pair per distinct approach.
    # getShortestPath is only a pre-filter (the demo re-checks each pair with
    # traci.simulation.findRoute at runtime); if it is unavailable/False we still
    # keep the pair as long as both edges exist and it is not a U-turn.
    seen_appr: set[str] = set()
    inject_routes: list[list[str]] = []
    for gi in green_idx:
        for a, t in phase_through[str(gi)]:
            if a in seen_appr or a == t:
                continue
            try:
                if net.getEdge(a) is None or net.getEdge(t) is None:
                    continue
                path, _ = net.getShortestPath(net.getEdge(a), net.getEdge(t))
                ok = path is not None
            except Exception:
                ok = True  # can't tell here — let runtime findRoute decide
            if ok:
                inject_routes.append([a, t])
                seen_appr.add(a)

    approach_edges = sorted(
        {a for grp in phase_lane_groups.values() for a in grp}
    )

    return dict(
        idx=idx,
        name=name,
        tls_id=sig["tls_id"],
        lon=round(sig["lon"], 6),
        lat=round(sig["lat"], 6),
        dist_m=dist_m,
        snapped_from_nearest=snapped,
        n_phases=len(states),
        phase_states=states,
        green_phases=green_idx,
        yellow_after=yellow_after,
        phase_axis=phase_axis,
        corridor_phases=corridor_phases,
        phase_lane_groups=phase_lane_groups,
        approach_edges=approach_edges,
        inject_routes=inject_routes,
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--max-dist", type=float, default=900.0,
                    help="Max chowk->signal snap distance in metres (default 900)")
    ap.add_argument("--with-jadibuti", action="store_true",
                    help="Keep Jadibuti as a separate signal (6 lights). Not "
                         "recommended: the Tinkune label then snaps ~650 m off.")
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "corridor.json"))
    ap.add_argument("--net", default=NET_FILE,
                    help="Network to scan (default: env.sumo_env.NET_FILE). Pass "
                         "data/kathmandu_corridor.net.xml to build the demo's "
                         "small corridor net.")
    args = ap.parse_args()

    targets = list(ALL_TARGETS)
    if not args.with_jadibuti:
        targets = [t for t in targets if t[0] != "Jadibuti"]  # fold into Tinkune node

    print(f"Reading network: {os.path.relpath(args.net, ROOT)}", flush=True)
    net = sumolib.net.readNet(args.net, withPrograms=True, withConnections=True)

    signals = _collect_signals(net)
    print(f"Usable signalised junctions: {len(signals)}\n", flush=True)

    assignment = _greedy_unique(signals, args.max_dist, targets)

    junctions = []
    idx = 0
    print(f"{'chowk':<14}{'assigned signal':<46}{'dist':>7}  note")
    print("-" * 82)
    for a in assignment:
        if "signal" not in a:
            print(f"{a['name']:<14}{'— MERGED —':<46}{'':>7}  "
                  f"shares {a['merged_with']} (nearest {a['nearest_dist_m']} m)")
            continue
        rec = _junction_record(idx, a["name"], a["signal"], a["dist_m"],
                               a["snapped"], net)
        junctions.append(rec)
        note = []
        if a["snapped"]:
            note.append(f"snapped (nearest {a['nearest_id']} @ {a['nearest_dist_m']} m is taken)")
        note.append(f"{len(rec['green_phases'])} green / {rec['n_phases']} phases")
        note.append(f"{len(rec['inject_routes'])} inject routes")
        print(f"{a['name']:<14}{a['signal']['tls_id']:<46}{a['dist_m']:>6}m  "
              + "; ".join(note))
        idx += 1

    lons = [j["lon"] for j in junctions]
    lats = [j["lat"] for j in junctions]
    bounds = dict(
        min_lon=min(lons), max_lon=max(lons),
        min_lat=min(lats), max_lat=max(lats),
    )
    span_x = _haversine(bounds["min_lon"], bounds["min_lat"],
                        bounds["max_lon"], bounds["min_lat"])
    span_y = _haversine(bounds["min_lon"], bounds["min_lat"],
                        bounds["min_lon"], bounds["max_lat"])

    merged_names = [a["name"] for a in assignment if "signal" not in a]

    doc = dict(
        _meta=dict(
            generated=datetime.now().isoformat(timespec="seconds"),
            net=os.path.relpath(args.net, ROOT),
            max_snap_dist_m=args.max_dist,
            n_junctions=len(junctions),
            targets=[dict(name=n, lon=lo, lat=la) for n, lo, la in targets],
            folded=[t[0] for t in ALL_TARGETS
                    if t[0] not in {x[0] for x in targets}],
            merged=merged_names,
            bounds=bounds,
            span_m=dict(x=round(span_x), y=round(span_y)),
        ),
        junctions=junctions,
    )

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)

    print("-" * 82)
    print(f"\ncorridor: {len(junctions)} distinct signals   "
          f"span ~{round(span_x)} m x {round(span_y)} m")
    if merged_names:
        print(f"merged (no distinct signal within {args.max_dist:.0f} m): "
              + ", ".join(merged_names))
    print(f"wrote {os.path.relpath(args.out, ROOT)}")


if __name__ == "__main__":
    main()
