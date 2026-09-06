"""
Per-junction time-series analysis for Part 2 of the reconciliation.

Runs the RL policy (stochastic, seed 42) for 3600 steps and records
corridor-aggregate + per-junction metrics at every 60 steps (~5 min sim).

Also records BOTH speed definitions side-by-side every step so the
divergence between demo_web.py and stall_comparison.py is visible
in the same run.

Writes:
  results/junction_timeseries.json    — per-junction snapshots
  results/speed_comparison.json       — both speed metrics side-by-side
"""

import json, os, sys, time
import numpy as np
import traci
from traci import constants as _C

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from env.sumo_env import (
    KathmanduTrafficEnv, LEGACY_CORRIDOR_TLS as CORRIDOR_TLS, DELTA_TIME,
    _LANE_SUB_VARS, N_PHASES,
)

STEPS       = 3600
SEED        = 42
PORT        = 55800
SNAP_EVERY  = 60     # record a snapshot every N steps (~5 min sim time)
RESULTS     = os.path.join(ROOT, "results")

_VEH_SUB_VARS = [
    _C.VAR_SPEED,
    _C.VAR_POSITION,
    _C.VAR_TYPE,
]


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
    print(f"[model] loaded: {os.path.basename(MODEL)}")

    env = KathmanduTrafficEnv(port=PORT, max_steps=STEPS)
    obs, _ = env.reset(seed=SEED)
    n_junctions = env.n_tls

    # Extra lane subscriptions
    lane_sub_vars = _LANE_SUB_VARS + [_C.LAST_STEP_OCCUPANCY, _C.VAR_MAXSPEED]
    all_lanes = set()
    for lanes in env._lanes_by_tls.values():
        all_lanes.update(lanes)
    for lane in all_lanes:
        if lane in traci.lane.getIDList():
            traci.lane.subscribe(lane, lane_sub_vars)

    # Lazy vehicle subscription for network-wide speed
    subscribed_vehs: set = set()
    traci.simulation.subscribe([
        _C.VAR_DEPARTED_VEHICLES_IDS,
        _C.VAR_ARRIVED_VEHICLES_IDS,
    ])

    # Storage
    snapshots = []          # list of {step, sim_time, corridor_speed, net_speed, junctions:[]}
    speed_comparison = []   # every step: {step, corridor_speed_kph, network_speed_kph, n_corridor_lanes, n_vehicles}

    t0 = time.time()
    cum_arrived = 0

    for step in range(STEPS):
        action, _ = model.predict(obs, deterministic=False)
        obs, _, done, trunc, _ = env.step(action)

        # Subscribe new/departed vehicles (for network-wide speed)
        sim_res = traci.simulation.getSubscriptionResults() or {}
        for vid in sim_res.get(_C.VAR_DEPARTED_VEHICLES_IDS, []):
            if vid not in subscribed_vehs:
                traci.vehicle.subscribe(vid, _VEH_SUB_VARS)
                subscribed_vehs.add(vid)
        for vid in sim_res.get(_C.VAR_ARRIVED_VEHICLES_IDS, []):
            subscribed_vehs.discard(vid)
        cum_arrived += traci.simulation.getArrivedNumber()

        sim_t = step * DELTA_TIME
        sim_time_str = f"{sim_t//60:02d}:{sim_t%60:02d}"

        # ── Network-wide speed (demo_web.py definition) ────────────────────
        # Mean of VAR_SPEED across ALL subscribed vehicles (4000+), including
        # those on the 46K-node network outside the corridor.
        net_speed_sum = net_n = 0.0
        for vid in list(subscribed_vehs):
            r = traci.vehicle.getSubscriptionResults(vid)
            if r:
                s = r.get(_C.VAR_SPEED, 0.0)
                net_speed_sum += s
                net_n += 1
        net_speed_kph = (net_speed_sum / net_n * 3.6) if net_n else 0.0

        # ── Corridor-lane speed (stall_comparison.py definition) ───────────
        # Mean of LAST_STEP_MEAN_SPEED across corridor lanes with vehicles.
        # An empty lane returns -1 and is excluded from the average.
        corr_speed_sum = corr_n = 0.0
        corr_wait = corr_halted = 0.0
        for tls_id in env._lanes_by_tls:
            for lane in set(env._lanes_by_tls[tls_id]):
                r = traci.lane.getSubscriptionResults(lane) or {}
                s = r.get(_C.LAST_STEP_MEAN_SPEED, -1.0)
                if s >= 0:
                    corr_speed_sum += s
                    corr_n += 1
                corr_wait   += r.get(_C.VAR_WAITING_TIME, 0.0)
                corr_halted += r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
        corr_speed_kph = (corr_speed_sum / corr_n * 3.6) if corr_n else 0.0

        speed_comparison.append({
            "step":             step,
            "sim_time":         sim_time_str,
            "net_speed_kph":    round(net_speed_kph, 1),
            "corr_speed_kph":   round(corr_speed_kph, 1),
            "n_vehicles_net":   int(net_n),
            "n_lanes_corr":     int(corr_n),
            "corr_halted":      int(corr_halted),
            "corr_wait":        round(corr_wait, 0),
        })

        # ── Per-junction snapshot (every SNAP_EVERY steps) ─────────────────
        if step % SNAP_EVERY == 0:
            junction_data = []
            for i, tls_id in enumerate(env.tls_ids):
                if tls_id not in env._lanes_by_tls:
                    junction_data.append({"j": i, "q": 0, "wait": 0, "spd": 0, "n": 0})
                    continue
                jq = jw = js_sum = js_n = jcnt = 0.0
                for lane in env._lanes_by_tls[tls_id]:
                    r = traci.lane.getSubscriptionResults(lane) or {}
                    jq  += r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                    jw  += r.get(_C.VAR_WAITING_TIME, 0.0)
                    jcnt += r.get(_C.LAST_STEP_VEHICLE_NUMBER, 0)
                    s = r.get(_C.LAST_STEP_MEAN_SPEED, -1.0)
                    if s >= 0:
                        js_sum += s
                        js_n   += 1
                j_spd_kph = (js_sum / js_n * 3.6) if js_n else 0.0
                junction_data.append({
                    "j":    i,
                    "q":    int(jq),
                    "wait": round(jw, 0),
                    "spd":  round(j_spd_kph, 1),
                    "cnt":  int(jcnt),
                })

            snapshots.append({
                "step":           step,
                "sim_time":       sim_time_str,
                "net_speed_kph":  round(net_speed_kph, 1),
                "corr_speed_kph": round(corr_speed_kph, 1),
                "n_veh_net":      int(net_n),
                "corr_halted":    int(corr_halted),
                "corr_wait":      round(corr_wait, 0),
                "cum_arrived":    cum_arrived,
                "junctions":      junction_data,
            })

            elapsed = time.time() - t0
            print(f"  step {step:>4} | {sim_time_str}"
                  f" | net={net_speed_kph:.0f}km/h"
                  f" | corr={corr_speed_kph:.0f}km/h"
                  f" | V_net={int(net_n)} H={int(corr_halted)}"
                  f" | {elapsed:.0f}s wall", flush=True)

        if done or trunc:
            break

    env.close()
    elapsed_total = time.time() - t0

    # ── Write outputs ──────────────────────────────────────────────────────
    ts_path = os.path.join(RESULTS, "junction_timeseries.json")
    sp_path = os.path.join(RESULTS, "speed_comparison.json")
    with open(ts_path, "w") as f:
        json.dump(snapshots, f, indent=2)
    # speed_comparison is large — write only every 5th step to keep size manageable
    with open(sp_path, "w") as f:
        json.dump(speed_comparison[::5], f, indent=2)

    print(f"\nDone — {STEPS} steps in {elapsed_total:.0f}s wall")
    print(f"  {ts_path}")
    print(f"  {sp_path}")

    # ── Print Part 2 table: per-junction at key checkpoints ────────────────
    checkpoints = [0, 60, 120, 180, 240, 300, 360, 420, 480, 540, 600, 660, 720]
    snap_by_step = {s["step"]: s for s in snapshots}

    print("\n" + "="*110)
    print("PART 2 — PER-JUNCTION QUEUE at checkpoints (every 60 steps = 5 min sim)")
    print("="*110)
    header = f"{'J':>3} | " + " | ".join(f"s{c:>4}" for c in checkpoints)
    print(header)
    print("-" * len(header))
    for j in range(n_junctions):
        row = f"J{j+1:02d} | "
        vals = []
        for c in checkpoints:
            snap = snap_by_step.get(c)
            if snap:
                jd = next((x for x in snap["junctions"] if x["j"] == j), None)
                vals.append(f"{jd['q']:>5}" if jd else "    ?")
            else:
                vals.append("    ?")
        row += " | ".join(vals)
        print(row)

    print("\n" + "="*110)
    print("PART 2 — PER-JUNCTION WAIT (s) at checkpoints")
    print("="*110)
    print(header)
    print("-" * len(header))
    for j in range(n_junctions):
        row = f"J{j+1:02d} | "
        vals = []
        for c in checkpoints:
            snap = snap_by_step.get(c)
            if snap:
                jd = next((x for x in snap["junctions"] if x["j"] == j), None)
                v = jd['wait'] if jd else 0
                vals.append(f"{v:>5.0f}" if jd else "    ?")
            else:
                vals.append("    ?")
        row += " | ".join(vals)
        print(row)

    print("\n" + "="*110)
    print("PART 1 — SPEED METRIC COMPARISON: network-wide vs corridor-only (every 60 steps)")
    print("="*110)
    print(f"{'step':>5} | {'sim_time':>8} | {'net_kph':>8} | {'corr_kph':>9} | {'n_veh':>6} | {'n_lane':>6} | {'halted':>6} | {'wait':>8}")
    print("-"*75)
    for s in snapshots:
        print(f"{s['step']:>5} | {s['sim_time']:>8} | "
              f"{s['net_speed_kph']:>8.1f} | {s['corr_speed_kph']:>9.1f} | "
              f"{s['n_veh_net']:>6} | "
              f"{s.get('n_lanes_corr', '?'):>6} | "
              f"{s['corr_halted']:>6} | "
              f"{s['corr_wait']:>8.0f}")


if __name__ == "__main__":
    main()
