import json
import sys
import time

sys.path.insert(0, ".")

import traci
from env.sumo_env import KathmanduTrafficEnv, CITY_TLS, DELTA_TIME

SEEDS = [42, 7, 123, 2026]
CAP_STEPS = 700
EMPTY_STREAK_STEPS = 60
ROTATION_PERIOD = 15


def junction_snapshot():
    snap = {}
    for tls_id in CITY_TLS:
        lanes = traci.trafficlight.getControlledLanes(tls_id)
        wait = sum(traci.lane.getWaitingTime(l) for l in lanes)
        queue = sum(traci.lane.getLastStepHaltingNumber(l) for l in lanes)
        count = sum(traci.lane.getLastStepVehicleNumber(l) for l in lanes)
        snap[tls_id] = {"wait": wait, "queue": queue, "count": count}
    return snap


def run_episode(env, seed):
    env.reset(seed=seed)
    rows = []
    rewards = []
    empty_streak = 0
    streak_start = None
    seen_traffic = False
    sustained_onset = None
    busy = {t: [None, None] for t in CITY_TLS}

    for i in range(CAP_STEPS):
        action = [(i // ROTATION_PERIOD) % 4] * 10
        _, reward, _, _, info = env.step(action)
        rewards.append(reward)
        sim_time = (env.step_count) * DELTA_TIME

        snap = junction_snapshot()
        if not seen_traffic and any(s["count"] > 0 for s in snap.values()):
            seen_traffic = True

        all_zero = all(
            s["wait"] == 0 and s["queue"] == 0 and s["count"] == 0
            for s in snap.values()
        )
        if all_zero:
            if empty_streak == 0:
                streak_start = sim_time
            empty_streak += 1
            if seen_traffic and empty_streak >= EMPTY_STREAK_STEPS:
                sustained_onset = streak_start
                break
        else:
            empty_streak = 0
            streak_start = None

        rows.append({"sim_time": sim_time, "junctions": snap})
        for t, s in snap.items():
            if s["count"] > 0:
                if busy[t][0] is None:
                    busy[t][0] = sim_time
                busy[t][1] = sim_time

    n = len(rewards)
    mean = sum(rewards) / n
    var = sum((r - mean) ** 2 for r in rewards) / n
    nonzero = sum(1 for r in rewards if r != 0.0)
    return {
        "seed": seed,
        "steps_ran": len(rows),
        "reward_mean": mean,
        "reward_var": var,
        "reward_nonzero_frac": nonzero / n,
        "sustained_empty_onset_sim_time": sustained_onset,
        "ended_empty": sustained_onset is not None,
        "busy_window": busy,
        "rows": rows,
    }


def aggregate(ep):
    agg = {}
    for t in CITY_TLS:
        waits = [r["junctions"][t]["wait"] for r in ep["rows"]]
        queues = [r["junctions"][t]["queue"] for r in ep["rows"]]
        counts = [r["junctions"][t]["count"] for r in ep["rows"]]
        busy_frac = sum(1 for c in counts if c > 0) / len(counts)
        agg[t] = {
            "max_wait": max(waits),
            "mean_wait": sum(waits) / len(waits),
            "max_queue": max(queues),
            "max_count": max(counts),
            "busy_frac": busy_frac,
            "busy_window_sim": ep["busy_window"][t],
        }
    return agg


def main():
    print("Loading env (reads 308MB net.xml) ...", flush=True)
    env = KathmanduTrafficEnv()
    t0 = time.time()
    results = []
    for seed in SEEDS:
        t1 = time.time()
        ep = run_episode(env, seed)
        ep["junction_summary"] = aggregate(ep)
        results.append(ep)
        print(
            f"seed {seed}: ran {ep['steps_ran']} steps, "
            f"reward_mean={ep['reward_mean']:.4f} var={ep['reward_var']:.4f} "
            f"nonzero={ep['reward_nonzero_frac']:.2f}, "
            f"sustained_empty={ep['sustained_empty_onset_sim_time']} "
            f"({time.time()-t1:.0f}s)",
            flush=True,
        )
    print(f"total wall: {time.time()-t0:.0f}s", flush=True)
    with open("/tmp/diag_stage0.json", "w") as f:
        json.dump(results, f, indent=1)
    print("wrote /tmp/diag_stage0.json", flush=True)


if __name__ == "__main__":
    main()
