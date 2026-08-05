"""
Traditional (fixed-time) traffic signal baseline — web server on port 8890.
Runs the same Kathmandu simulation but with a FIXED-TIME signal plan
(the way most city signals work today), so the AI dashboard can show
a live before/after comparison.

Run: python3 scripts/demo_trad.py  (serves /data on http://localhost:8890)
"""
import os, sys, time, argparse, subprocess, json, threading, numpy as np, traci
from http.server import HTTPServer, BaseHTTPRequestHandler

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import CONFIG_FILE

PORT = 8890
sim_data = {"vehicles": {}, "stats": {}, "locations": {}, "time": 0, "step": 0}
sumo_lock = threading.Lock()

VEHICLE_COLORS = {
    "motorcycle": "#00cc00", "car": "#e03030", "microbus": "#0066ff",
    "bus": "#ff8800", "tempo": "#cc44cc",
}


def lonlat(x, y):
    lon = 85.19865 + (x / 27706.06) * (85.481771 - 85.19865)
    lat = 27.434034 + (y / 26255.83) * (27.839400 - 27.434034)
    return lon, lat


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/data":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            with sumo_lock:
                self.wfile.write(json.dumps(sim_data).encode())
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"traditional baseline /data endpoint")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=3600)
    parser.add_argument("--tls", type=int, default=10)
    parser.add_argument("--port", type=int, default=8890)
    parser.add_argument("--traciport", type=int, default=54050, help="TraCI port")
    args = parser.parse_args()

    from env.sumo_env import KathmanduTrafficEnv, CITY_TLS
    env = KathmanduTrafficEnv(tls_ids=CITY_TLS[:args.tls])
    env.n_tls = len(env.tls_ids)
    env.close()

    global PORT
    PORT = args.port
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"\n  Traditional baseline at http://localhost:{PORT}/data")

    total_steps = args.steps
    proc = subprocess.Popen(["sumo", "-c", CONFIG_FILE, "--remote-port", str(args.traciport),
                              "--no-step-log", "--no-warnings", "true",
                              "--time-to-teleport", "-1", "--seed", "7",
                              "--end", str(total_steps * 5 + 100)])
    for attempt in range(60):
        time.sleep(0.5)
        try:
            traci.init(args.traciport)
            break
        except Exception:
            if attempt == 59:
                proc.kill()
                return

    # Fixed-time plan: each TLS cycles phases every FIXED steps.
    # A realistic pre-timed signal gives each direction ~30s green (full cycle 120s),
    # matching evaluate.py's fixed_time_policy.
    FIXED_CYCLE = 6  # change phase every 6 action-steps (~30s)
    for tls_id in env.tls_ids:
        if tls_id in traci.trafficlight.getIDList():
            traci.trafficlight.setPhase(tls_id, 0)

    step = 0
    cum_arrived = 0
    cum_departed = 0
    try:
        while step < total_steps:
            # Traditional policy: rotate phases on a fixed clock (no sensing)
            if step % FIXED_CYCLE == 0:
                for i, tls_id in enumerate(env.tls_ids):
                    if tls_id in traci.trafficlight.getIDList():
                        n_phases = len(traci.trafficlight.getAllProgramLogics(tls_id)[0].phases)
                        traci.trafficlight.setPhase(tls_id, (step // FIXED_CYCLE + i) % n_phases)

            # getDeparted/ArrivedNumber are PER-STEP counts that reset each
            # simulationStep, so accumulate across all 5 substeps for cumulative totals.
            for _ in range(5):
                traci.simulationStep()
                cum_departed += traci.simulation.getDepartedNumber()
                cum_arrived += traci.simulation.getArrivedNumber()
            step += 1

            # Per-TLS metrics
            locations_data = {}
            total_wait = 0
            max_queue = 0
            halted = 0
            for i, tls_id in enumerate(env.tls_ids):
                if tls_id not in traci.trafficlight.getIDList():
                    continue
                lanes = list(dict.fromkeys(traci.trafficlight.getControlledLanes(tls_id)))
                total_lane_wait = 0
                total_lane_halt = 0
                total_lane_count = 0
                total_speed = 0
                lane_count = 0
                for lane in lanes:
                    total_lane_wait += traci.lane.getWaitingTime(lane)
                    total_lane_halt += traci.lane.getLastStepHaltingNumber(lane)
                    total_lane_count += traci.lane.getLastStepVehicleNumber(lane)
                    s = traci.lane.getLastStepMeanSpeed(lane)
                    if s >= 0:
                        total_speed += s
                        lane_count += 1
                    q = traci.lane.getLastStepHaltingNumber(lane)
                    if q > max_queue: max_queue = q
                phase = traci.trafficlight.getPhase(tls_id)
                locations_data[str(i)] = {
                    "queue": int(total_lane_halt),
                    "wait": round(total_lane_wait, 1),
                    "count": int(total_lane_count),
                    "speed": round(total_speed / max(lane_count, 1), 2),
                    "phase": int(phase),
                }
                total_wait += total_lane_wait
                halted += total_lane_halt

            vehicles = traci.vehicle.getIDList()
            vdata = {}
            counts = {"motorcycle": 0, "car": 0, "microbus": 0, "bus": 0, "tempo": 0}
            for vid in vehicles:
                try:
                    vt = traci.vehicle.getTypeID(vid)
                    pos = traci.vehicle.getPosition(vid)
                    lon, lat = lonlat(pos[0], pos[1])
                    speed = traci.vehicle.getSpeed(vid)
                    angle = traci.vehicle.getAngle(vid)
                    vdata[vid] = [lon, lat, VEHICLE_COLORS.get(vt, "#888"),
                                  {"motorcycle": 3, "car": 5, "microbus": 6, "bus": 8, "tempo": 4}.get(vt, 4),
                                  round(speed, 1), round(angle, 0)]
                    counts[vt] = counts.get(vt, 0) + 1
                except Exception:
                    pass

            mean_speed = 0
            if vehicles:
                speeds = [traci.vehicle.getSpeed(v) for v in vehicles[:200]]
                mean_speed = sum(speeds) / len(speeds) if speeds else 0

            t = step * 5
            with sumo_lock:
                sim_data["vehicles"] = vdata
                sim_data["locations"] = locations_data
                sim_data["stats"] = {
                    **counts,
                    "total_vehicles": len(vehicles),
                    "halted": halted,
                    "speed": round(mean_speed, 1),
                    "wait": round(total_wait, 1),
                    "max_queue": max_queue,
                    "arrived": cum_arrived,
                    "departed": cum_departed,
                    "agent": "Traditional",
                    "tls": len(env.tls_ids),
                    "last_reward": round(-total_wait / 1000.0, 1),
                    "progress": (step / total_steps) * 100,
                }
                sim_data["time"] = f"{t//60:02d}:{t%60:02d}"
                sim_data["step"] = step

            if step % 50 == 0:
                print(f"  TRAD Step {step:>4} | {t//60:02d}:{t%60:02d} | "
                      f"V:{len(vehicles)} H:{halted} Wait:{total_wait:.0f}s", flush=True)

    except KeyboardInterrupt:
        pass
    finally:
        traci.close()


if __name__ == "__main__":
    main()
