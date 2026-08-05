import sys
import time

sys.path.insert(0, ".")

import traci
from env.sumo_env import KathmanduTrafficEnv, CITY_TLS, DELTA_TIME

MITRA = "cluster_1791496040_2169477231"
SEED = 42
CAP = 700
ROT = 15


def main():
    env = KathmanduTrafficEnv()
    env.reset(seed=SEED)
    ph_dist = {}
    setphase = 0
    blocked_by_min_green = 0
    dur_hist = []
    rows = []
    for i in range(CAP):
        action = [(i // ROT) % 4] * 10
        desired = int(action[0])
        current = traci.trafficlight.getPhase(MITRA)
        duration = env.current_phase_duration[MITRA]
        if desired != current and duration >= 10:
            traci.trafficlight.setPhase(MITRA, desired % 4)
            setphase += 1
            env.current_phase_duration[MITRA] = 0
        elif desired != current and duration < 10:
            blocked_by_min_green += 1
        else:
            env.current_phase_duration[MITRA] += DELTA_TIME
        ph_dist[current] = ph_dist.get(current, 0) + 1
        dur_hist.append(env.current_phase_duration[MITRA])
        _, _, _, _, _ = env.step(action)
        lanes = traci.trafficlight.getControlledLanes(MITRA)
        wait = sum(traci.lane.getWaitingTime(l) for l in lanes)
        q = sum(traci.lane.getLastStepHaltingNumber(l) for l in lanes)
        n = sum(traci.lane.getLastStepVehicleNumber(l) for l in lanes)
        rows.append((i, current, desired, duration, wait, q, n))

    print(f"phase distribution (current phase seen): {dict(sorted(ph_dist.items()))}")
    print(f"setPhase calls: {setphase}, blocked-by-min-green: {blocked_by_min_green}")
    print(f"max observed current_phase_duration: {max(dur_hist)}s")
    print("sim-time window samples: (step, phase_before, desired, min_green_dur, wait, queue, count)")
    for r in rows[::100]:
        print(f"  t={r[0]*5:5d}s ph={r[1]} want={r[2]} dur={r[3]} wait={r[4]:8.0f} q={r[5]:2d} n={r[6]:2d}")
    print(f"wait>0 steps: {sum(1 for r in rows if r[4]>0)}/{len(rows)}, "
          f"count>0 steps: {sum(1 for r in rows if r[6]>0)}/{len(rows)}")
    env.close()


if __name__ == "__main__":
    main()
