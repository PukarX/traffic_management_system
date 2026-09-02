"""
Route trace for vehicles stuck at J11 under the RL policy.

Runs the RL policy until J11 vehicles are permanently stuck (~step 341+),
then for each vehicle currently on J11's controlled lanes:
  1. Gets its full assigned route (ordered edge list)
  2. Gets its current position (edge ID)
  3. Checks whether J8's blocked edges (-1182391264, -232095627#0)
     appear in that route, and where relative to J11 edges

Also:
  - Identifies the parent edges of the blocked lanes at J8
  - Checks edge occupancy time-series between J8 and J11 (spillback signature)
  - Validates the "3.0% == sole approach" question for -1182391264_0

Writes results/j11_route_trace.json
"""

import json, os, sys, time
import numpy as np
import traci
from traci import constants as _C

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from env.sumo_env import (
    KathmanduTrafficEnv, CORRIDOR_TLS, DELTA_TIME, _LANE_SUB_VARS, N_PHASES,
)

SEED    = 42
PORT    = 55950
RESULTS = os.path.join(ROOT, "results")

# The two focus junctions
J8_TLS  = CORRIDOR_TLS[7]   # cluster_10979986426_8651544309
J11_TLS = CORRIDOR_TLS[10]  # cluster_2177065994_2177065996

# J8's starved lanes (3.0% green under RL)
J8_STARVED_LANES  = {"-1182391264_0", "-232095627#0_1"}
# Parent edges (strip _N suffix)
J8_STARVED_EDGES  = {"-1182391264", "-232095627#0"}

# J11's controlled lanes (from phase_analysis.json)
J11_LANES = {
    "-194610102#11_0", "-194610102#11_1",
    "194610102#10_0", "194610102#10_1",
    "1374146951_0",
}
J11_EDGES = {"-194610102#11", "194610102#10", "1374146951"}


def main():
    os.makedirs(RESULTS, exist_ok=True)

    # Load RL model
    from stable_baselines3 import PPO
    MODEL = os.path.join(ROOT, "results", "defense", "models_tgnn",
                         "ppo_kathmandu_parallel_final.zip")
    try:
        from models.tgnn_extractor import TGNFeatureExtractor
        co = {"features_extractor_class": TGNFeatureExtractor,
              "features_extractor_kwargs": {"use_layer_norm": False}}
    except ImportError:
        co = {}
    model = PPO.load(MODEL, device="cpu", custom_objects=co)
    print(f"[model] loaded")

    # Run until well past step 341 (J8 permanent stall onset)
    # We stop at step 420 to have both junctions in stable stall state
    RUN_STEPS = 420

    env = KathmanduTrafficEnv(port=PORT, max_steps=RUN_STEPS)
    obs, _ = env.reset(seed=SEED)

    # Subscribe vehicles for route info
    subscribed_vehs = set()
    traci.simulation.subscribe([
        _C.VAR_DEPARTED_VEHICLES_IDS,
        _C.VAR_ARRIVED_VEHICLES_IDS,
    ])

    # Extra lane subscriptions
    lane_sub_vars = _LANE_SUB_VARS + [_C.LAST_STEP_OCCUPANCY]
    all_lanes = set()
    for lanes in env._lanes_by_tls.values():
        all_lanes.update(lanes)
    for lane in all_lanes:
        if lane in traci.lane.getIDList():
            traci.lane.subscribe(lane, lane_sub_vars)

    # Vehicle subscription vars
    veh_sub = [
        _C.VAR_ROAD_ID,       # current edge
        _C.VAR_SPEED,
        _C.VAR_WAITING_TIME,
        _C.VAR_ROUTE_ID,
    ]

    # Track which edges are occupied over time (for spillback signature)
    # Sample every 10 steps for edges between J8 and J11
    # The edges in spatial order: J8-blocked → downstream → J11
    # We'll record occupancy for the starved edges and J11 edges
    tracked_edges = list(J8_STARVED_EDGES) + list(J11_EDGES)
    occupancy_series = {e: [] for e in tracked_edges}
    occ_steps = []

    t0 = time.time()
    for step in range(RUN_STEPS):
        action, _ = model.predict(obs, deterministic=False)
        obs, _, done, trunc, _ = env.step(action)

        # Subscribe/unsubscribe vehicles
        sim_res = traci.simulation.getSubscriptionResults() or {}
        for vid in sim_res.get(_C.VAR_DEPARTED_VEHICLES_IDS, []):
            if vid not in subscribed_vehs:
                traci.vehicle.subscribe(vid, veh_sub)
                subscribed_vehs.add(vid)
        for vid in sim_res.get(_C.VAR_ARRIVED_VEHICLES_IDS, []):
            subscribed_vehs.discard(vid)

        # Track occupancy every 10 steps
        if step % 10 == 0:
            occ_steps.append(step)
            for edge in tracked_edges:
                # occupancy via lane (take lane _0 for each edge)
                lane_id = f"{edge}_0"
                if lane_id in traci.lane.getIDList():
                    occ = traci.lane.getLastStepVehicleNumber(lane_id)
                else:
                    occ = 0
                occupancy_series[edge].append(occ)

        sim_t = step * DELTA_TIME
        if step % 60 == 0:
            # Show J8 and J11 queue
            j8_q = sum(
                (traci.lane.getSubscriptionResults(l) or {}).get(
                    _C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                for l in env._lanes_by_tls.get(J8_TLS, [])
            )
            j11_q = sum(
                (traci.lane.getSubscriptionResults(l) or {}).get(
                    _C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                for l in env._lanes_by_tls.get(J11_TLS, [])
            )
            print(f"  step {step:>3} | {sim_t//60:02.0f}:{sim_t%60:02.0f}"
                  f" | J8 q={j8_q} | J11 q={j11_q}"
                  f" | {time.time()-t0:.0f}s", flush=True)

        if done or trunc:
            break

    # ── At step 420, identify stuck vehicles ──────────────────────────────────
    print(f"\nAt step 420 ({RUN_STEPS*DELTA_TIME//60} min sim):")
    print("Collecting route traces for all vehicles on J11/J8 controlled lanes...")

    # ── A: Vehicles currently ON J11 controlled lanes ─────────────────────────
    j11_veh_details = []
    j11_all_lanes = env._lanes_by_tls.get(J11_TLS, [])

    for lane in j11_all_lanes:
        try:
            vehs_on_lane = traci.lane.getLastStepVehicleIDs(lane)
        except Exception:
            vehs_on_lane = []
        for vid in vehs_on_lane:
            try:
                route   = traci.vehicle.getRoute(vid)
                cur_edge = traci.vehicle.getRoadID(vid)
                wait    = traci.vehicle.getWaitingTime(vid)
                speed   = traci.vehicle.getSpeed(vid)
                route_idx = traci.vehicle.getRouteIndex(vid)
            except Exception as e:
                print(f"  Could not query {vid}: {e}")
                continue

            # Check if any J8 starved edge is in the route
            j8_starved_in_route = [e for e in route if e in J8_STARVED_EDGES]
            j11_edges_in_route  = [e for e in route if e in J11_EDGES]

            # Position of J8 starved edge vs J11 edge in the route
            route_analysis = []
            for i, edge in enumerate(route):
                tag = ""
                if edge in J8_STARVED_EDGES:
                    tag = "*** J8-BLOCKED ***"
                elif edge in J11_EDGES:
                    tag = "--- J11 ---"
                elif edge in {J8_TLS, J11_TLS}:
                    tag = "(junction)"
                route_analysis.append({"idx": i, "edge": edge, "tag": tag})

            j11_veh_details.append({
                "vehicle_id":      vid,
                "lane":            lane,
                "current_edge":    cur_edge,
                "wait_s":          round(wait, 1),
                "speed":           round(speed, 2),
                "route_length":    len(route),
                "route_idx":       route_idx,
                "j8_starved_edges_in_route": j8_starved_in_route,
                "j11_edges_in_route":        j11_edges_in_route,
                "j8_before_j11":   (
                    any(e in J8_STARVED_EDGES for e in route) and
                    any(e in J11_EDGES for e in route) and
                    min((route.index(e) for e in route if e in J8_STARVED_EDGES), default=999) <
                    min((route.index(e) for e in route if e in J11_EDGES), default=999)
                ),
                "route_snippet":   route_analysis[max(0,route_idx-3):route_idx+8],
            })

    # ── B: Vehicles on J8 starved lanes ──────────────────────────────────────
    j8_starved_vehs = []
    for lane in j11_all_lanes:
        pass  # already done above

    # Also check J8's starved lanes directly
    starved_lane_ids = list(J8_STARVED_LANES)
    for lane in starved_lane_ids:
        if lane not in traci.lane.getIDList():
            continue
        try:
            vehs = traci.lane.getLastStepVehicleIDs(lane)
        except Exception:
            vehs = []
        for vid in vehs:
            try:
                route    = traci.vehicle.getRoute(vid)
                cur_edge = traci.vehicle.getRoadID(vid)
                wait     = traci.vehicle.getWaitingTime(vid)
                route_idx = traci.vehicle.getRouteIndex(vid)
            except Exception:
                continue
            j8_starved_vehs.append({
                "vehicle_id": vid,
                "lane": lane,
                "current_edge": cur_edge,
                "wait_s": round(wait, 1),
                "route_length": len(route),
                "route_idx": route_idx,
            })

    # ── C: Phase analysis confirmation ────────────────────────────────────────
    # Confirm -1182391264_0 is the sole representative of its approach group
    j8_prog = traci.trafficlight.getAllProgramLogics(J8_TLS)[0]
    ctrl_links = traci.trafficlight.getControlledLinks(J8_TLS)
    sig_to_lanes = {}
    for sig_idx, group in enumerate(ctrl_links):
        lanes = set()
        for link in group:
            if link:
                lanes.add(link[0])
        sig_to_lanes[sig_idx] = lanes

    # Find which signal indices belong to phase 4 (rrrrrrrrrGGGgGrr)
    phase4 = j8_prog.phases[4]
    phase4_green_sigs = [i for i, ch in enumerate(phase4.state) if ch in "gG"]
    phase4_green_lanes = set()
    for sig in phase4_green_sigs:
        phase4_green_lanes.update(sig_to_lanes.get(sig, set()))

    phase6 = j8_prog.phases[6]
    phase6_green_sigs = [i for i, ch in enumerate(phase6.state) if ch in "gG"]
    phase6_green_lanes = set()
    for sig in phase6_green_sigs:
        phase6_green_lanes.update(sig_to_lanes.get(sig, set()))

    env.close()

    # ── Print results ──────────────────────────────────────────────────────────
    print()
    print("=" * 70)
    print("TIMING CHECK")
    print("=" * 70)
    print("From stall_comparison_rl.jsonl:")
    print("  J11 first stall:        sim_step 70  (sim-time 05:50)")
    print("  J8 permanent stall:     sim_step 341 (sim-time 28:25)")
    print()
    print("  J11 stalled 271 steps BEFORE J8's permanent onset.")
    print("  Spillback from J8 CANNOT explain J11's initial stall.")
    print("  Spillback could only explain persistent stalling AFTER step 341.")

    print()
    print("=" * 70)
    print("J11 VEHICLES AT STEP 420")
    print("=" * 70)
    if not j11_veh_details:
        print("  No vehicles found on J11 controlled lanes at step 420.")
    for v in j11_veh_details:
        print(f"\n  Vehicle: {v['vehicle_id']}")
        print(f"    Current edge:        {v['current_edge']}")
        print(f"    Wait time:           {v['wait_s']}s")
        print(f"    Speed:               {v['speed']} m/s")
        print(f"    Route length:        {v['route_length']} edges")
        print(f"    Position in route:   edge #{v['route_idx']}")
        print(f"    J8 starved edges in route: {v['j8_starved_edges_in_route']}")
        print(f"    J8 before J11 in route:    {v['j8_before_j11']}")
        print(f"    Route snippet (around current position):")
        for r in v['route_snippet']:
            marker = "  <-- CURRENT" if r['idx'] == v['route_idx'] else ""
            tag = f"  {r['tag']}" if r['tag'] else ""
            print(f"      [{r['idx']:>3}] {r['edge']:<30}{tag}{marker}")

    print()
    print("=" * 70)
    print("J8 STARVED LANES — VEHICLES AT STEP 420")
    print("=" * 70)
    print(f"  Vehicles on {list(J8_STARVED_LANES)}: {len(j8_starved_vehs)}")
    for v in j8_starved_vehs[:5]:
        print(f"    {v['vehicle_id']}: wait={v['wait_s']}s  edge={v['current_edge']}")

    print()
    print("=" * 70)
    print("PHASE 4 AND 6 APPROACH CONFIRMATION")
    print("=" * 70)
    print(f"  Phase 4 state: {phase4.state}")
    print(f"  Phase 4 green signal indices: {phase4_green_sigs}")
    print(f"  Phase 4 controlled lanes (green): {sorted(phase4_green_lanes)}")
    print()
    print(f"  Phase 6 state: {phase6.state}")
    print(f"  Phase 6 green signal indices: {phase6_green_sigs}")
    print(f"  Phase 6 controlled lanes (green): {sorted(phase6_green_lanes)}")
    print()
    # Is -1182391264_0 the sole rep of its approach, or do phases 4+6 share it?
    in_phase4 = "-1182391264_0" in phase4_green_lanes
    in_phase6 = "-1182391264_0" in phase6_green_lanes
    print(f"  -1182391264_0 in phase 4 green lanes: {in_phase4}")
    print(f"  -1182391264_0 in phase 6 green lanes: {in_phase6}")
    all_approach_c = phase4_green_lanes | phase6_green_lanes
    print(f"  Full Approach-C lane set (phase 4 ∪ phase 6): {sorted(all_approach_c)}")
    print()
    print("  ANSWER: the 3.0% green share for -1182391264_0 reflects that")
    print("  RL selected phase 4 only 3.0% of steps AND phase 6 zero times.")
    print("  Under fixed-timer: phase 4 = 15.3% + phase 6 = 31.9% = 47.2% combined.")
    print("  The 3.0% and 47.2% are NOT the same calculation — RL's 3% comes solely")
    print("  from phase 4, while fixed-timer's 47.2% comes from both phases 4 and 6.")

    print()
    print("=" * 70)
    print("OCCUPANCY SERIES (edges near J8-blocked and J11, sampled every 10 steps)")
    print("=" * 70)
    print(f"  {'Edge':<30} steps: {occ_steps[::4]}")
    for edge, occs in occupancy_series.items():
        label = ""
        if edge in J8_STARVED_EDGES: label = " [J8-STARVED]"
        elif edge in J11_EDGES:      label = " [J11]"
        print(f"  {edge:<30}{label}: {occs[::4]}")

    # Save
    out = {
        "timing_check": {
            "j11_first_stall_step": 70,
            "j8_permanent_stall_step": 341,
            "j11_stalled_steps_before_j8_permanent": 271,
            "spillback_hypothesis": "REFUTED by timing — J11 stalled 271 steps before J8 became permanently blocked",
        },
        "j11_vehicles_at_step420": j11_veh_details,
        "j8_starved_vehicles_at_step420": j8_starved_vehs[:10],
        "approach_c_confirmation": {
            "phase4_green_lanes": sorted(phase4_green_lanes),
            "phase6_green_lanes": sorted(phase6_green_lanes),
            "lane_1182391264_in_phase4": in_phase4,
            "lane_1182391264_in_phase6": in_phase6,
        },
        "occupancy_steps": occ_steps,
        "occupancy_series": occupancy_series,
    }
    out_path = os.path.join(RESULTS, "j11_route_trace.json")
    with open(out_path, "w") as f:
        json.dump(out, f, indent=2)
    print(f"\nSaved to {out_path}")


if __name__ == "__main__":
    main()
