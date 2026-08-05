import subprocess
import sys
import time

sys.path.insert(0, ".")

import traci

CONFIG = "data/kathmandu.sumocfg"
STEP_COUNT = 100


def mem_avail_mb():
    try:
        out = subprocess.check_output(["free", "-h"]).decode()
        return out
    except FileNotFoundError:
        import re
        v = subprocess.check_output(["vm_stat"]).decode()
        page = re.search(r"page size of (\d+) bytes", v)
        page_size = int(page.group(1)) if page else 4096
        free_m = re.search(r"free:\s+(\d+)", v)
        inact_m = re.search(r"inactive:\s+(\d+)", v)
        f = int(free_m.group(1)) if free_m else 0
        i = int(inact_m.group(1)) if inact_m else 0
        return f"vm_stat: free+inactive = {(f+i)*page_size/1024/1024:.0f} MB"


def sumo_rss_kb():
    out = subprocess.check_output(["pgrep", "-f", "sumo"]).decode().split()
    total = 0
    per = []
    for pid in out:
        try:
            rss = int(subprocess.check_output(["ps", "-o", "rss=", "-p", pid]).decode().strip())
        except Exception:
            rss = 0
        per.append((pid, rss))
        total += rss
    return total, per


def make_cmd(port):
    return [
        "sumo",
        "-c", CONFIG,
        "--no-step-log",
        "--no-warnings", "true",
        "--seed", "42",
    ]


def main():
    print("=== BASELINE ===")
    print(mem_avail_mb().strip())

    t = time.time()
    traci.start(make_cmd(8813), label="w1")
    t_start1 = time.time() - t
    for _ in range(STEP_COUNT):
        traci.simulationStep()
    rss1, per1 = sumo_rss_kb()
    print(f"\n=== after worker 1 (port 8813), start+{STEP_COUNT} steps in {time.time()-t:.1f}s ===")
    print(f"start(8813) wall: {t_start1:.2f}s; RSS={rss1/1024:.1f}MB  {per1}")
    print(mem_avail_mb().strip())

    t = time.time()
    traci.start(make_cmd(8814), label="w2")
    t_start2 = time.time() - t
    traci.switch("w2")
    for _ in range(STEP_COUNT):
        traci.simulationStep()
    rss2, per2 = sumo_rss_kb()
    print(f"\n=== after worker 2 (port 8814), start+{STEP_COUNT} steps in {time.time()-t:.1f}s ===")
    print(f"start(8814) wall: {t_start2:.2f}s; RSS={rss2/1024:.1f}MB  {per2}")
    print(mem_avail_mb().strip())

    # per-process RSS of each sumo child (the reliable per-worker number)
    child1 = [p for p in per1 if p[1] > 100_000]
    child2 = [p for p in per2 if p[1] > 100_000]
    print(f"\nper-sumo-child RSS: worker1={child1[0][1]/1024:.1f}MB worker2={child2[-1][1]/1024:.1f}MB")
    print(f"est workers @12-core cap w/ 51GB avail: {int((51*1024)/max(child1[0][1]/1024, child2[-1][1]/1024, 1))}")

    # restart / reset cost: close + re-start on same port
    print("\n=== reset/restart timing (close + traci.start same port) x3 ===")
    for i in range(3):
        t0 = time.time()
        traci.switch("w2")
        traci.close()
        traci.start(make_cmd(8814), label="w2")
        traci.switch("w2")
        for _ in range(10):
            traci.simulationStep()
        print(f"  cycle {i}: close+start+10steps = {time.time()-t0:.2f}s")
    traci.switch("w2")
    traci.close()


if __name__ == "__main__":
    main()
