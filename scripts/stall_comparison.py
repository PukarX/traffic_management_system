"""
Stall comparison: RL (stochastic) vs Fixed-timer — 3600 steps each, seed 42.

Runs both policies using the production KathmanduTrafficEnv, collecting:
  - Per-step speed, halted, wait (corridor-scoped)
  - Stall events (same window-endpoint logic as demo_web.py)

Writes:
  results/stall_comparison_rl.jsonl
  results/stall_comparison_fixed.jsonl
  results/stall_comparison_summary.json   ← the comparison table

Usage:
  source venv/bin/activate
  python3 scripts/stall_comparison.py
"""

import json, os, sys, time
import numpy as np
import traci
from traci import constants as _C

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from env.sumo_env import (
    KathmanduTrafficEnv, LEGACY_CORRIDOR_TLS as CORRIDOR_TLS, DELTA_TIME, HISTORY_STEPS,
    FEATS_PER_NODE, _QUEUE_MAX, _WAIT_MAX, _SPEED_MAX, _ELAPSED_MAX,
    _LANE_SUB_VARS, N_PHASES,
)

STEPS     = 3600
SEED      = 42
BASE_PORT = 55700
RESULTS   = os.path.join(ROOT, "results")

# ── Stall detector (identical logic to demo_web.py) ────────────────────────────
STALL_WINDOW    = 5      # steps
STALL_MIN_WAIT  = 200    # seconds
STALL_THRESHOLD = 0.85   # queue must drop to < 85% of window-start to exit stall

def detect_stall(q_hist: list, q_now: float, w_now: float) -> bool:
    if len(q_hist) < STALL_WINDOW or q_now <= 0 or w_now < STALL_MIN_WAIT:
        return False
    window_start = q_hist[-STALL_WINDOW]
    window_end   = q_hist[-1]
    return window_start > 0 and window_end >= window_start * STALL_THRESHOLD


# ── Single-policy run ──────────────────────────────────────────────────────────
def run_policy(label: str, policy_fn, port: int, steps: int = STEPS, seed: int = SEED):
    """
    Run `policy_fn(step, obs) -> action_array` for `steps` steps.

    Returns:
        summary dict, stall_log list, per-step series dict
    """
    print(f"\n[{label}] Starting {steps}-step run (port {port}, seed {seed})…")
    env = KathmanduTrafficEnv(port=port, max_steps=steps)
    obs, _ = env.reset(seed=seed)

    # Subscribe lanes for per-step metrics
    lane_sub_vars = _LANE_SUB_VARS + [_C.LAST_STEP_OCCUPANCY, _C.VAR_MAXSPEED]
    all_lanes = set()
    for lanes in env._lanes_by_tls.values():
        all_lanes.update(lanes)
    for lane in all_lanes:
        if lane in traci.lane.getIDList():
            traci.lane.subscribe(lane, lane_sub_vars)

    # Per-junction histories for stall detector
    q_hists = {str(i): [] for i in range(env.n_tls)}
    stall_state = {str(i): {"active": False, "start_step": 0, "start_wait": 0.0}
                   for i in range(env.n_tls)}
    stall_log  = []
    n_stalls_total = 0

    series = {"speed_kph": [], "halted": [], "wait": [], "arrived_cum": []}
    cum_arrived = 0
    t0 = time.time()

    for step in range(steps):
        action = policy_fn(step, obs)
        obs, reward, done, trunc, _ = env.step(action)

        # Collect corridor metrics
        total_wait   = 0.0
        total_halted = 0
        total_speed  = 0.0
        speed_n      = 0

        for tls_id in env._lanes_by_tls:
            for lane in set(env._lanes_by_tls[tls_id]):
                r = traci.lane.getSubscriptionResults(lane) or {}
                total_wait   += r.get(_C.VAR_WAITING_TIME, 0.0)
                total_halted += r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                s = r.get(_C.LAST_STEP_MEAN_SPEED, -1.0)
                if s >= 0:
                    total_speed += s
                    speed_n += 1

        cum_arrived += traci.simulation.getArrivedNumber()
        mean_spd_kph = (total_speed / speed_n * 3.6) if speed_n else 0.0
        sim_t = step * DELTA_TIME
        sim_time_str = f"{sim_t // 60:02d}:{sim_t % 60:02d}"

        series["speed_kph"].append(round(mean_spd_kph, 2))
        series["halted"].append(total_halted)
        series["wait"].append(round(total_wait, 1))
        series["arrived_cum"].append(cum_arrived)

        # Per-junction stall detection
        for i, tls_id in enumerate(env.tls_ids):
            key = str(i)
            if tls_id not in env._lanes_by_tls:
                continue
            q_sum = w_sum = 0.0
            for lane in env._lanes_by_tls[tls_id]:
                r = traci.lane.getSubscriptionResults(lane) or {}
                q_sum += r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                w_sum += r.get(_C.VAR_WAITING_TIME, 0.0)

            h = q_hists[key]
            h.append(q_sum)
            if len(h) > 20:
                h.pop(0)

            is_stall = detect_stall(h, q_sum, w_sum)
            prev = stall_state[key]

            if is_stall and not prev["active"]:
                ev = {
                    "junction_idx": i,
                    "event":        "stall_start",
                    "sim_time":     sim_time_str,
                    "sim_step":     step,
                    "wait_at_start": round(w_sum, 1),
                    "queue_at_start": int(q_sum),
                }
                stall_log.append(ev)
                stall_state[key] = {"active": True,
                                    "start_step": step,
                                    "start_wait": w_sum}
                n_stalls_total += 1

            elif not is_stall and prev["active"]:
                dur = step - prev["start_step"]
                ev = {
                    "junction_idx": i,
                    "event":        "stall_end",
                    "sim_time":     sim_time_str,
                    "sim_step":     step,
                    "duration_steps": dur,
                    "duration_s":   dur * DELTA_TIME,
                    "wait_at_end":  round(w_sum, 1),
                    "queue_at_end": int(q_sum),
                }
                stall_log.append(ev)
                stall_state[key] = {"active": False,
                                    "start_step": 0, "start_wait": 0.0}

        if step % 120 == 0:
            elapsed = time.time() - t0
            print(f"  [{label}] step {step:>4}/{steps} | {sim_time_str}"
                  f" | Spd:{mean_spd_kph:.0f}km/h H:{total_halted}"
                  f" | stalls_so_far={n_stalls_total}"
                  f" | {elapsed:.0f}s wall", flush=True)

        if done or trunc:
            break

    env.close()

    # Any junctions still stalled at end-of-run → mark as never resolved
    for key, st in stall_state.items():
        if st["active"]:
            dur = steps - st["start_step"]
            stall_log.append({
                "junction_idx": int(key),
                "event":        "stall_end_of_run",
                "sim_step":     steps,
                "duration_steps": dur,
                "duration_s":   dur * DELTA_TIME,
                "never_resolved": True,
            })

    # Snapshots at step 600 and step 3600
    def snap(s_idx):
        if s_idx >= len(series["speed_kph"]):
            s_idx = len(series["speed_kph"]) - 1
        return {
            "speed_kph":   series["speed_kph"][s_idx],
            "halted":      series["halted"][s_idx],
            "wait":        series["wait"][s_idx],
            "arrived_cum": series["arrived_cum"][s_idx],
        }

    # First stall
    starts = [e for e in stall_log if e["event"] == "stall_start"]
    first_stall_time  = starts[0]["sim_time"]  if starts else "none"
    first_stall_junc  = starts[0]["junction_idx"] if starts else None
    # How many stalls never resolved?
    never_resolved = sum(1 for e in stall_log if e.get("never_resolved"))

    summary = {
        "policy":              label,
        "total_steps":         steps,
        "n_stall_starts":      len(starts),
        "n_never_resolved":    never_resolved,
        "first_stall_time":    first_stall_time,
        "first_stall_junc":    first_stall_junc,
        "snap_step600":        snap(119),   # step 120 = sim 600s
        "snap_step3600":       snap(719),   # step 720 = sim 3600s
        "snap_final":          snap(len(series["speed_kph"])-1),
    }

    elapsed_wall = time.time() - t0
    print(f"  [{label}] Done — {steps} steps in {elapsed_wall:.0f}s wall"
          f"  stall_starts={len(starts)}  never_resolved={never_resolved}")
    return summary, stall_log, series


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    os.makedirs(RESULTS, exist_ok=True)

    # ── RL policy ─────────────────────────────────────────────────────────────
    from stable_baselines3 import PPO
    MODEL_PATH = os.path.join(ROOT, "results", "defense", "models_tgnn",
                              "ppo_kathmandu_parallel_final.zip")
    try:
        from models.tgnn_extractor import TGNFeatureExtractor
        co = {"features_extractor_class": TGNFeatureExtractor,
              "features_extractor_kwargs": {"use_layer_norm": False}}
    except ImportError:
        co = {}
    model = PPO.load(MODEL_PATH, device="cpu", custom_objects=co)
    print(f"[model] loaded: {os.path.basename(MODEL_PATH)}")

    # Need a live env to extract TLS set before running
    _probe = KathmanduTrafficEnv(port=BASE_PORT+99, max_steps=1)
    rl_obs_dim = model.observation_space.shape[0]
    _probe.close()

    def rl_policy(step, obs):
        act, _ = model.predict(obs, deterministic=False)
        return act

    # ── Fixed-timer policy ────────────────────────────────────────────────────
    # build_fixed_green_step() needs a live env — we'll build it inside the run
    # by using a closure that defers the env reference.
    _fixed_env_ref = [None]

    def fixed_policy(step, obs):
        env = _fixed_env_ref[0]
        if env is None:
            return np.zeros(12, dtype=np.int64)
        # Cycle only through green phases, 30s each, staggered by TLS index
        green_s = 30
        acts = []
        for i, tls_id in enumerate(env.tls_ids):
            green = env._green_phases.get(tls_id, set(range(4)))
            green_list = sorted(green)
            if not green_list:
                acts.append(0)
                continue
            k = ((step // (green_s // DELTA_TIME)) + i) % len(green_list)
            acts.append(green_list[k])
        return np.array(acts, dtype=np.int64)

    # Wrap the fixed policy to capture the env reference on first step
    _fixed_step_cache = [None]

    def fixed_policy_init(step, obs):
        # on step 0, env is freshly reset — access it via the hack below
        return fixed_policy(step, obs)

    # ── Run RL ────────────────────────────────────────────────────────────────
    print("\n" + "="*60)
    print("B1: RL (stochastic) — 3600 steps")
    print("="*60)

    rl_summary, rl_log, rl_series = run_policy(
        "RL_stoch", rl_policy, port=BASE_PORT, steps=STEPS, seed=SEED
    )

    # ── Run Fixed-timer ───────────────────────────────────────────────────────
    print("\n" + "="*60)
    print("B1: Fixed-timer — 3600 steps")
    print("="*60)

    # For fixed-timer we need the env reference for green_phases.
    # Patch: run it through a wrapper that stores the env.
    class _FixedRunner:
        def __init__(self):
            self.env = None
        def __call__(self, step, obs):
            return fixed_policy(step, obs)

    runner = _FixedRunner()
    _fixed_env_ref[0] = None

    # Custom run for fixed-timer — set env ref after reset
    def run_fixed():
        env = KathmanduTrafficEnv(port=BASE_PORT+1, max_steps=STEPS)
        obs, _ = env.reset(seed=SEED)
        _fixed_env_ref[0] = env   # give fixed_policy access to green_phases

        lane_sub_vars = _LANE_SUB_VARS + [_C.LAST_STEP_OCCUPANCY, _C.VAR_MAXSPEED]
        all_lanes = set()
        for lanes in env._lanes_by_tls.values():
            all_lanes.update(lanes)
        for lane in all_lanes:
            if lane in traci.lane.getIDList():
                traci.lane.subscribe(lane, lane_sub_vars)

        q_hists = {str(i): [] for i in range(env.n_tls)}
        stall_state = {str(i): {"active": False, "start_step": 0, "start_wait": 0.0}
                       for i in range(env.n_tls)}
        stall_log = []
        n_stalls_total = 0
        series = {"speed_kph": [], "halted": [], "wait": [], "arrived_cum": []}
        cum_arrived = 0
        t0 = time.time()
        label = "fixed_timer"

        for step in range(STEPS):
            action = fixed_policy(step, obs)
            obs, reward, done, trunc, _ = env.step(action)

            total_wait = total_halted = 0.0
            total_speed = speed_n = 0
            for tls_id in env._lanes_by_tls:
                for lane in set(env._lanes_by_tls[tls_id]):
                    r = traci.lane.getSubscriptionResults(lane) or {}
                    total_wait   += r.get(_C.VAR_WAITING_TIME, 0.0)
                    total_halted += r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                    s = r.get(_C.LAST_STEP_MEAN_SPEED, -1.0)
                    if s >= 0:
                        total_speed += s
                        speed_n += 1
            cum_arrived += traci.simulation.getArrivedNumber()
            mean_spd_kph = (total_speed / speed_n * 3.6) if speed_n else 0.0
            sim_t = step * DELTA_TIME
            sim_time_str = f"{sim_t//60:02d}:{sim_t%60:02d}"

            series["speed_kph"].append(round(mean_spd_kph, 2))
            series["halted"].append(int(total_halted))
            series["wait"].append(round(total_wait, 1))
            series["arrived_cum"].append(cum_arrived)

            for i, tls_id in enumerate(env.tls_ids):
                key = str(i)
                if tls_id not in env._lanes_by_tls:
                    continue
                q_sum = w_sum = 0.0
                for lane in env._lanes_by_tls[tls_id]:
                    r = traci.lane.getSubscriptionResults(lane) or {}
                    q_sum += r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                    w_sum += r.get(_C.VAR_WAITING_TIME, 0.0)
                h = q_hists[key]
                h.append(q_sum)
                if len(h) > 20: h.pop(0)

                is_stall = detect_stall(h, q_sum, w_sum)
                prev = stall_state[key]
                if is_stall and not prev["active"]:
                    stall_log.append({
                        "junction_idx": i, "event": "stall_start",
                        "sim_time": sim_time_str, "sim_step": step,
                        "wait_at_start": round(w_sum,1), "queue_at_start": int(q_sum),
                    })
                    stall_state[key] = {"active": True,
                                        "start_step": step, "start_wait": w_sum}
                    n_stalls_total += 1
                elif not is_stall and prev["active"]:
                    dur = step - prev["start_step"]
                    stall_log.append({
                        "junction_idx": i, "event": "stall_end",
                        "sim_time": sim_time_str, "sim_step": step,
                        "duration_steps": dur, "duration_s": dur*DELTA_TIME,
                        "wait_at_end": round(w_sum,1), "queue_at_end": int(q_sum),
                    })
                    stall_state[key] = {"active": False,
                                        "start_step": 0, "start_wait": 0.0}

            if step % 120 == 0:
                elapsed = time.time() - t0
                print(f"  [{label}] step {step:>4}/{STEPS} | {sim_time_str}"
                      f" | Spd:{mean_spd_kph:.0f}km/h H:{int(total_halted)}"
                      f" | stalls={n_stalls_total} | {elapsed:.0f}s wall", flush=True)
            if done or trunc:
                break

        env.close()
        for key, st in stall_state.items():
            if st["active"]:
                dur = STEPS - st["start_step"]
                stall_log.append({"junction_idx": int(key),
                                   "event": "stall_end_of_run", "sim_step": STEPS,
                                   "duration_steps": dur, "duration_s": dur*DELTA_TIME,
                                   "never_resolved": True})

        starts = [e for e in stall_log if e["event"] == "stall_start"]
        never_resolved = sum(1 for e in stall_log if e.get("never_resolved"))

        def snap(s_idx):
            s_idx = min(s_idx, len(series["speed_kph"])-1)
            return {k: series[k][s_idx] for k in series}

        summary = {
            "policy": label,
            "total_steps": STEPS,
            "n_stall_starts": len(starts),
            "n_never_resolved": never_resolved,
            "first_stall_time": starts[0]["sim_time"] if starts else "none",
            "first_stall_junc": starts[0]["junction_idx"] if starts else None,
            "snap_step600":  snap(119),
            "snap_step3600": snap(719),
            "snap_final":    snap(len(series["speed_kph"])-1),
        }
        elapsed_wall = time.time() - t0
        print(f"  [{label}] Done — {STEPS} steps in {elapsed_wall:.0f}s"
              f"  stall_starts={len(starts)}  never_resolved={never_resolved}")
        return summary, stall_log, series

    fx_summary, fx_log, fx_series = run_fixed()

    # ── Save logs ──────────────────────────────────────────────────────────────
    def save_jsonl(log, path):
        with open(path, "w") as f:
            for e in log:
                f.write(json.dumps(e) + "\n")

    rl_log_path = os.path.join(RESULTS, "stall_comparison_rl.jsonl")
    fx_log_path = os.path.join(RESULTS, "stall_comparison_fixed.jsonl")
    save_jsonl(rl_log, rl_log_path)
    save_jsonl(fx_log, fx_log_path)

    summ_path = os.path.join(RESULTS, "stall_comparison_summary.json")
    with open(summ_path, "w") as f:
        json.dump({"rl_stoch": rl_summary, "fixed_timer": fx_summary}, f, indent=2)

    # ── Print comparison table ─────────────────────────────────────────────────
    print("\n" + "="*70)
    print("B2/B3: STALL COMPARISON TABLE")
    print("="*70)

    def fmt_snap(s):
        return (f"speed={s['speed_kph']:.0f}km/h  "
                f"stuck={s['halted']}  wait={s['wait']:.0f}s  "
                f"arrived={s['arrived_cum']}")

    rows = [
        ("Policy",                        "RL (stochastic)",             "Fixed-timer"),
        ("Total stall_start events",      rl_summary["n_stall_starts"],  fx_summary["n_stall_starts"]),
        ("Stalls never resolved",         rl_summary["n_never_resolved"],fx_summary["n_never_resolved"]),
        ("First stall detected",          rl_summary["first_stall_time"],fx_summary["first_stall_time"]),
        ("First stall junction idx",      rl_summary["first_stall_junc"],fx_summary["first_stall_junc"]),
        ("@ step 120 (~600s sim)",        fmt_snap(rl_summary["snap_step600"]),  fmt_snap(fx_summary["snap_step600"])),
        ("@ step 720 (~3600s sim)",       fmt_snap(rl_summary["snap_step3600"]), fmt_snap(fx_summary["snap_step3600"])),
        ("@ final step",                  fmt_snap(rl_summary["snap_final"]),    fmt_snap(fx_summary["snap_final"])),
    ]
    col_w = 32
    for label, rl_val, fx_val in rows:
        print(f"  {label:<28} | {str(rl_val):<{col_w}} | {fx_val}")

    # Interpret
    print()
    print("INTERPRETATION:")
    rl_f  = rl_summary["first_stall_time"]
    fx_f  = fx_summary["first_stall_time"]
    rl_nr = rl_summary["n_never_resolved"]
    fx_nr = fx_summary["n_never_resolved"]
    rl_ns = rl_summary["n_stall_starts"]
    fx_ns = fx_summary["n_stall_starts"]

    # Convert first stall time to seconds for comparison
    def t2s(ts):
        if ts == "none":
            return 999999
        m, s = ts.split(":")
        return int(m)*60 + int(s)

    rl_fs = t2s(rl_f)
    fx_fs = t2s(fx_f)
    diff_s = fx_fs - rl_fs

    if fx_f == "none" and rl_f != "none":
        verdict = "(b) Policy problem — RL stalls, fixed-timer never does"
    elif rl_f == "none" and fx_f != "none":
        verdict = "RL better — RL never stalls, fixed-timer does"
    elif abs(diff_s) < 60:
        verdict = ("(a) Demand problem — both policies stall at nearly the same time"
                   f" (RL {rl_f} vs fixed {fx_f}, diff={diff_s}s). "
                   "Route demand likely exceeds network capacity regardless of policy.")
    elif fx_fs > rl_fs + 60:
        verdict = (f"(b) Policy problem — fixed-timer stays stable {diff_s}s longer "
                   f"(RL stalls at {rl_f}, fixed at {fx_f}). "
                   "RL policy is likely creating local starvation at J8/J11.")
    else:
        verdict = (f"(a/b mixed) — RL stalls {abs(diff_s)}s earlier than fixed-timer "
                   f"(RL {rl_f}, fixed {fx_f}). Likely demand-dominated with "
                   "marginal RL-induced aggravation.")

    print(f"  {verdict}")
    print()
    print(f"  Logs saved to:")
    print(f"    {rl_log_path}")
    print(f"    {fx_log_path}")
    print(f"    {summ_path}")


if __name__ == "__main__":
    main()
