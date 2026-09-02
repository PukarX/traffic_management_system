"""
Phase history analysis for J8 (idx 7) and J11 (idx 10).

Runs RL (stochastic) and Fixed-timer for STEPS steps, recording at every
step the active phase index and the RYGS state string for those two
junctions.  From this it derives:
  - Green-time share per approach lane under each policy
  - Maximum gap between consecutive greens per approach
  - Whether the stuck queue is on the approach getting least green

Writes:
  results/phase_analysis.json   — full phase counts + approach breakdown
  results/phase_log_rl.jsonl    — every step record for RL
  results/phase_log_fx.jsonl    — every step record for fixed-timer

Usage:
  source venv/bin/activate
  python3 scripts/phase_analysis.py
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

STEPS    = 3600
SEED     = 42
RESULTS  = os.path.join(ROOT, "results")

# The two junctions we care about
FOCUS = {
    7:  {"name": "J8",  "tls_id": CORRIDOR_TLS[7]},
    10: {"name": "J11", "tls_id": CORRIDOR_TLS[10]},
}


def run_with_phase_log(label: str, policy_fn, port: int):
    """
    Run policy_fn for STEPS steps.
    At every step, for each focus junction, record:
      - phase index
      - RYGS state string
      - per-lane queue from subscription cache

    Returns phase_log list and approach_summary dict.
    """
    print(f"\n[{label}] starting {STEPS}-step run on port {port}…")
    env = KathmanduTrafficEnv(port=port, max_steps=STEPS)
    obs, _ = env.reset(seed=SEED)

    # Extra subscriptions
    lane_sub_vars = _LANE_SUB_VARS + [_C.LAST_STEP_OCCUPANCY, _C.VAR_MAXSPEED]
    all_lanes = set()
    for lanes in env._lanes_by_tls.values():
        all_lanes.update(lanes)
    for lane in all_lanes:
        if lane in traci.lane.getIDList():
            traci.lane.subscribe(lane, lane_sub_vars)

    # Subscribe TLS for RYGS state
    for idx, info in FOCUS.items():
        tls_id = info["tls_id"]
        if tls_id in traci.trafficlight.getIDList():
            traci.trafficlight.subscribe(tls_id, [
                _C.TL_CURRENT_PHASE,
                _C.TL_RED_YELLOW_GREEN_STATE,
            ])

    # --- Build approach map once (phase → controlled lane groups with green) ---
    approach_map = {}   # tls_id -> {phase_idx: [lane_ids_that_get_green]}
    for idx, info in FOCUS.items():
        tls_id = info["tls_id"]
        if tls_id not in traci.trafficlight.getIDList():
            continue
        prog = traci.trafficlight.getAllProgramLogics(tls_id)[0]
        ctrl_links = traci.trafficlight.getControlledLinks(tls_id)

        # Build signal_idx -> incoming lane map
        sig_to_lanes = {}
        for sig_idx, group in enumerate(ctrl_links):
            lanes = set()
            for link in group:
                if link:
                    lanes.add(link[0])
            sig_to_lanes[sig_idx] = lanes

        phase_green_lanes = {}
        for p_idx, phase in enumerate(prog.phases):
            state = phase.state
            green_lanes = set()
            for sig_idx, ch in enumerate(state):
                if ch in "gG" and sig_idx in sig_to_lanes:
                    green_lanes.update(sig_to_lanes[sig_idx])
            phase_green_lanes[p_idx] = sorted(green_lanes)

        approach_map[tls_id] = phase_green_lanes

        n_phases_here = len(prog.phases)
        print(f"  [{label}] {info['name']} ({tls_id[:20]}…): {n_phases_here} phases defined")
        for p_idx, g_lanes in phase_green_lanes.items():
            state = prog.phases[p_idx].state
            print(f"    phase {p_idx}: state={state[:16]}…  green_lanes={len(g_lanes)}")

    # ------- main loop -------
    phase_log = []          # one record per step
    t0 = time.time()

    # Per-junction accumulators:
    # green_steps[tls_id][lane] = steps where that lane had green
    green_steps = {info["tls_id"]: {} for info in FOCUS.values()}
    # last_green[tls_id][lane] = step of last green (for gap tracking)
    last_green  = {info["tls_id"]: {} for info in FOCUS.values()}
    # max_gap[tls_id][lane] = longest gap (steps) without green for that lane
    max_gap     = {info["tls_id"]: {} for info in FOCUS.values()}

    for step in range(STEPS):
        action = policy_fn(step, obs)
        obs, reward, done, trunc, _ = env.step(action)

        sim_t = step * DELTA_TIME
        record = {"step": step, "sim_t": sim_t}

        for idx, info in FOCUS.items():
            tls_id = info["tls_id"]
            if tls_id not in traci.trafficlight.getIDList():
                continue

            sub = traci.trafficlight.getSubscriptionResults(tls_id) or {}
            phase_idx = int(sub.get(_C.TL_CURRENT_PHASE, 0))
            rygs = sub.get(_C.TL_RED_YELLOW_GREEN_STATE, "")

            # Queue at this junction (controlled lanes)
            j_queue = 0
            for lane in env._lanes_by_tls.get(tls_id, []):
                r = traci.lane.getSubscriptionResults(lane) or {}
                j_queue += r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)

            record[info["name"]] = {
                "phase": phase_idx,
                "rygs":  rygs[:32] if rygs else "",   # truncate for storage
                "queue": j_queue,
            }

            # Update green-time and gap accumulators
            green_lanes_this_phase = approach_map.get(tls_id, {}).get(phase_idx, [])
            for lane in green_lanes_this_phase:
                green_steps[tls_id][lane] = green_steps[tls_id].get(lane, 0) + 1
                # gap tracking: close gap
                if lane in last_green[tls_id]:
                    gap = step - last_green[tls_id][lane]
                    if gap > max_gap[tls_id].get(lane, 0):
                        max_gap[tls_id][lane] = gap
                last_green[tls_id][lane] = step

        phase_log.append(record)

        if step % 120 == 0:
            j8_q = record.get("J8", {}).get("queue", "?")
            j11_q = record.get("J11", {}).get("queue", "?")
            j8_p = record.get("J8", {}).get("phase", "?")
            j11_p = record.get("J11", {}).get("phase", "?")
            print(f"  [{label}] step {step:>4} | {sim_t//60:02.0f}:{sim_t%60:02.0f}"
                  f" | J8: phase={j8_p} q={j8_q}"
                  f" | J11: phase={j11_p} q={j11_q}"
                  f" | {time.time()-t0:.0f}s wall", flush=True)

        if done or trunc:
            break

    env.close()
    elapsed = time.time() - t0
    print(f"  [{label}] done — {step+1} steps in {elapsed:.0f}s wall")

    # --- Build approach summary ---
    approach_summary = {}
    for idx, info in FOCUS.items():
        tls_id = info["tls_id"]
        gs     = green_steps[tls_id]
        mg     = max_gap[tls_id]
        lg     = last_green[tls_id]
        total  = step + 1   # actual steps run

        lanes_data = {}
        for lane, g_count in gs.items():
            pct = g_count / total * 100
            # gap from last_green to end-of-run
            end_gap = total - lg.get(lane, total)
            final_gap = max(mg.get(lane, 0), end_gap)
            lanes_data[lane] = {
                "green_steps":  g_count,
                "green_pct":    round(pct, 1),
                "max_gap_steps": final_gap,
                "max_gap_s":    final_gap * DELTA_TIME,
            }

        # Sort lanes by green_pct ascending (least-served first)
        sorted_lanes = sorted(lanes_data.items(), key=lambda x: x[1]["green_pct"])

        approach_summary[info["name"]] = {
            "tls_id": tls_id,
            "total_steps": total,
            "lanes": lanes_data,
            "least_green_lane": sorted_lanes[0][0] if sorted_lanes else None,
            "least_green_pct":  sorted_lanes[0][1]["green_pct"] if sorted_lanes else None,
            "most_green_lane":  sorted_lanes[-1][0] if sorted_lanes else None,
            "most_green_pct":   sorted_lanes[-1][1]["green_pct"] if sorted_lanes else None,
        }

    return phase_log, approach_summary


# ── Main ──────────────────────────────────────────────────────────────────────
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

    def rl_policy(step, obs):
        act, _ = model.predict(obs, deterministic=False)
        return act

    # Fixed-timer policy (same as stall_comparison.py)
    _fx_env = [None]

    def fx_policy(step, obs):
        env = _fx_env[0]
        if env is None:
            return np.zeros(12, dtype=np.int64)
        green_s = 30
        acts = []
        for i, tls_id in enumerate(env.tls_ids):
            green = env._green_phases.get(tls_id, set(range(4)))
            gl = sorted(green)
            if not gl:
                acts.append(0)
                continue
            k = ((step // (green_s // DELTA_TIME)) + i) % len(gl)
            acts.append(gl[k])
        return np.array(acts, dtype=np.int64)

    # ── RL run ────────────────────────────────────────────────────────────────
    rl_log, rl_summary = run_with_phase_log("RL_stoch", rl_policy, port=55900)

    # ── Fixed-timer run (set env ref inside run) ──────────────────────────────
    def run_fx():
        env = KathmanduTrafficEnv(port=55901, max_steps=STEPS)
        obs, _ = env.reset(seed=SEED)
        _fx_env[0] = env

        lane_sub_vars = _LANE_SUB_VARS + [_C.LAST_STEP_OCCUPANCY, _C.VAR_MAXSPEED]
        all_lanes = set()
        for lanes in env._lanes_by_tls.values():
            all_lanes.update(lanes)
        for lane in all_lanes:
            if lane in traci.lane.getIDList():
                traci.lane.subscribe(lane, lane_sub_vars)
        for idx, info in FOCUS.items():
            tls_id = info["tls_id"]
            if tls_id in traci.trafficlight.getIDList():
                traci.trafficlight.subscribe(tls_id, [
                    _C.TL_CURRENT_PHASE, _C.TL_RED_YELLOW_GREEN_STATE,
                ])

        # Build approach map
        approach_map = {}
        for idx, info in FOCUS.items():
            tls_id = info["tls_id"]
            if tls_id not in traci.trafficlight.getIDList():
                continue
            prog = traci.trafficlight.getAllProgramLogics(tls_id)[0]
            ctrl_links = traci.trafficlight.getControlledLinks(tls_id)
            sig_to_lanes = {}
            for sig_idx, group in enumerate(ctrl_links):
                lanes = set()
                for link in group:
                    if link: lanes.add(link[0])
                sig_to_lanes[sig_idx] = lanes
            phase_green_lanes = {}
            for p_idx, phase in enumerate(prog.phases):
                green_lanes = set()
                for sig_idx, ch in enumerate(phase.state):
                    if ch in "gG" and sig_idx in sig_to_lanes:
                        green_lanes.update(sig_to_lanes[sig_idx])
                phase_green_lanes[p_idx] = sorted(green_lanes)
            approach_map[tls_id] = phase_green_lanes

        phase_log = []
        green_steps = {info["tls_id"]: {} for info in FOCUS.values()}
        last_green  = {info["tls_id"]: {} for info in FOCUS.values()}
        max_gap     = {info["tls_id"]: {} for info in FOCUS.values()}
        t0 = time.time()

        for step in range(STEPS):
            action = fx_policy(step, obs)
            obs, reward, done, trunc, _ = env.step(action)

            sim_t = step * DELTA_TIME
            record = {"step": step, "sim_t": sim_t}

            for idx, info in FOCUS.items():
                tls_id = info["tls_id"]
                if tls_id not in traci.trafficlight.getIDList():
                    continue
                sub = traci.trafficlight.getSubscriptionResults(tls_id) or {}
                phase_idx = int(sub.get(_C.TL_CURRENT_PHASE, 0))
                rygs = sub.get(_C.TL_RED_YELLOW_GREEN_STATE, "")
                j_queue = sum(
                    (traci.lane.getSubscriptionResults(l) or {}).get(
                        _C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                    for l in env._lanes_by_tls.get(tls_id, [])
                )
                record[info["name"]] = {
                    "phase": phase_idx, "rygs": rygs[:32] if rygs else "",
                    "queue": j_queue,
                }
                for lane in approach_map.get(tls_id, {}).get(phase_idx, []):
                    green_steps[tls_id][lane] = green_steps[tls_id].get(lane, 0) + 1
                    if lane in last_green[tls_id]:
                        gap = step - last_green[tls_id][lane]
                        if gap > max_gap[tls_id].get(lane, 0):
                            max_gap[tls_id][lane] = gap
                    last_green[tls_id][lane] = step

            phase_log.append(record)

            if step % 120 == 0:
                j8_q = record.get("J8", {}).get("queue", "?")
                j11_q = record.get("J11", {}).get("queue", "?")
                j8_p = record.get("J8", {}).get("phase", "?")
                print(f"  [fixed] step {step:>4} | {sim_t//60:02.0f}:{sim_t%60:02.0f}"
                      f" | J8: phase={j8_p} q={j8_q}"
                      f" | J11: phase={record.get('J11',{}).get('phase','?')} q={j11_q}"
                      f" | {time.time()-t0:.0f}s wall", flush=True)
            if done or trunc:
                break

        env.close()
        elapsed = time.time() - t0
        print(f"  [fixed] done — {step+1} steps in {elapsed:.0f}s wall")

        # Summary
        total = step + 1
        approach_summary = {}
        for idx, info in FOCUS.items():
            tls_id = info["tls_id"]
            gs, mg, lg = green_steps[tls_id], max_gap[tls_id], last_green[tls_id]
            lanes_data = {}
            for lane, g_count in gs.items():
                end_gap = total - lg.get(lane, total)
                final_gap = max(mg.get(lane, 0), end_gap)
                lanes_data[lane] = {
                    "green_steps": g_count,
                    "green_pct":   round(g_count / total * 100, 1),
                    "max_gap_steps": final_gap,
                    "max_gap_s": final_gap * DELTA_TIME,
                }
            sl = sorted(lanes_data.items(), key=lambda x: x[1]["green_pct"])
            approach_summary[info["name"]] = {
                "tls_id": tls_id, "total_steps": total, "lanes": lanes_data,
                "least_green_lane": sl[0][0] if sl else None,
                "least_green_pct":  sl[0][1]["green_pct"] if sl else None,
                "most_green_lane":  sl[-1][0] if sl else None,
                "most_green_pct":   sl[-1][1]["green_pct"] if sl else None,
            }
        return phase_log, approach_summary

    fx_log, fx_summary = run_fx()

    # ── Save ──────────────────────────────────────────────────────────────────
    with open(os.path.join(RESULTS, "phase_log_rl.jsonl"), "w") as f:
        for rec in rl_log:
            f.write(json.dumps(rec) + "\n")
    with open(os.path.join(RESULTS, "phase_log_fx.jsonl"), "w") as f:
        for rec in fx_log:
            f.write(json.dumps(rec) + "\n")

    analysis = {"RL_stoch": rl_summary, "fixed_timer": fx_summary}
    with open(os.path.join(RESULTS, "phase_analysis.json"), "w") as f:
        json.dump(analysis, f, indent=2)

    # ── Print results ─────────────────────────────────────────────────────────
    print()
    print("=" * 72)
    print("PART 1 + 2: GREEN-TIME DISTRIBUTION PER APPROACH LANE")
    print("=" * 72)

    for jname in ["J8", "J11"]:
        print(f"\n{'─'*72}")
        print(f"  {jname}")
        print(f"{'─'*72}")

        for policy_label, summary in [("RL (stoch)", rl_summary),
                                       ("Fixed-timer", fx_summary)]:
            jdata = summary.get(jname, {})
            lanes = jdata.get("lanes", {})
            total = jdata.get("total_steps", 1)
            print(f"\n  [{policy_label}]  total_steps={total}")
            if not lanes:
                print("    No lane data.")
                continue

            # Sort by green_pct ascending
            sorted_lanes = sorted(lanes.items(), key=lambda x: x[1]["green_pct"])
            print(f"  {'Lane':<40} {'Green%':>7} {'Green steps':>12} {'Max gap (s)':>12}")
            print(f"  {'-'*73}")
            for lane, d in sorted_lanes:
                print(f"  {lane:<40} {d['green_pct']:>6.1f}%"
                      f" {d['green_steps']:>12}"
                      f" {d['max_gap_s']:>11.0f}s")

        # Compare least-green lane between policies
        rl_min_pct = rl_summary.get(jname, {}).get("least_green_pct")
        fx_min_pct = fx_summary.get(jname, {}).get("least_green_pct")
        rl_min_lane = rl_summary.get(jname, {}).get("least_green_lane", "?")
        fx_min_lane = fx_summary.get(jname, {}).get("least_green_lane", "?")
        print(f"\n  COMPARISON at {jname}:")
        print(f"    RL least-served lane: {rl_min_lane[:30]} → {rl_min_pct}% green")
        print(f"    FX least-served lane: {fx_min_lane[:30]} → {fx_min_pct}% green")
        if rl_min_pct is not None and fx_min_pct is not None:
            if rl_min_pct < fx_min_pct * 0.5:
                verdict = f"RL starves this lane ({rl_min_pct}% vs {fx_min_pct}% under fixed)"
            elif abs(rl_min_pct - fx_min_pct) < 5:
                verdict = f"Similar green share ({rl_min_pct}% vs {fx_min_pct}%) — NOT starvation"
            else:
                verdict = f"Moderate disparity ({rl_min_pct}% vs {fx_min_pct}%)"
            print(f"    → {verdict}")

    # ── Part 3: cross-reference queue with green time ─────────────────────────
    print()
    print("=" * 72)
    print("PART 2: QUEUE vs GREEN-TIME CROSS-REFERENCE")
    print("=" * 72)
    print()

    # Find which lanes have non-zero queue at J8 under RL
    # Use last 10 steps of rl_log for J8 queue
    j8_tls = FOCUS[7]["tls_id"]
    j11_tls = FOCUS[10]["tls_id"]

    # Sample queue at steps 300-341 (last stall_start era) from rl_log
    sample_steps = [300, 310, 320, 330, 340]
    print("  J8 phase distribution around permanent-stall onset (RL, steps 300–340):")
    for rec in rl_log:
        if rec["step"] in sample_steps:
            j8 = rec.get("J8", {})
            print(f"    step {rec['step']:>4}  phase={j8.get('phase','?')}"
                  f"  queue={j8.get('queue','?')}"
                  f"  rygs={j8.get('rygs','?')[:20]}")

    print()
    print("  J8 phase distribution same steps (FIXED-TIMER):")
    for rec in fx_log:
        if rec["step"] in sample_steps:
            j8 = rec.get("J8", {})
            print(f"    step {rec['step']:>4}  phase={j8.get('phase','?')}"
                  f"  queue={j8.get('queue','?')}"
                  f"  rygs={j8.get('rygs','?')[:20]}")

    print()
    print("  Phase distribution count at J8 — all 3600 steps (RL):")
    j8_phase_counts_rl = {}
    for rec in rl_log:
        p = rec.get("J8", {}).get("phase")
        if p is not None:
            j8_phase_counts_rl[p] = j8_phase_counts_rl.get(p, 0) + 1
    for p, cnt in sorted(j8_phase_counts_rl.items()):
        pct = cnt / len(rl_log) * 100
        print(f"    phase {p}: {cnt:>5} steps ({pct:.1f}%)")

    print()
    print("  Phase distribution count at J8 — all 3600 steps (FIXED-TIMER):")
    j8_phase_counts_fx = {}
    for rec in fx_log:
        p = rec.get("J8", {}).get("phase")
        if p is not None:
            j8_phase_counts_fx[p] = j8_phase_counts_fx.get(p, 0) + 1
    for p, cnt in sorted(j8_phase_counts_fx.items()):
        pct = cnt / len(fx_log) * 100
        print(f"    phase {p}: {cnt:>5} steps ({pct:.1f}%)")

    print()
    print("  Phase distribution count at J11 — RL:")
    j11_phase_counts_rl = {}
    for rec in rl_log:
        p = rec.get("J11", {}).get("phase")
        if p is not None:
            j11_phase_counts_rl[p] = j11_phase_counts_rl.get(p, 0) + 1
    for p, cnt in sorted(j11_phase_counts_rl.items()):
        pct = cnt / len(rl_log) * 100
        print(f"    phase {p}: {cnt:>5} steps ({pct:.1f}%)")

    print()
    print("  Phase distribution count at J11 — FIXED-TIMER:")
    j11_phase_counts_fx = {}
    for rec in fx_log:
        p = rec.get("J11", {}).get("phase")
        if p is not None:
            j11_phase_counts_fx[p] = j11_phase_counts_fx.get(p, 0) + 1
    for p, cnt in sorted(j11_phase_counts_fx.items()):
        pct = cnt / len(fx_log) * 100
        print(f"    phase {p}: {cnt:>5} steps ({pct:.1f}%)")

    print(f"\nOutputs in {RESULTS}/")


if __name__ == "__main__":
    main()
