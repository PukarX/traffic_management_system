"""
Web-based live traffic visualization — organized by place.
Shows per-location metrics for each Kathmandu intersection.
Run: python3 scripts/demo_web.py --model results/models/ppo_kathmandu_final.zip
"""

import os, sys, time, argparse, subprocess, json, threading, webbrowser, numpy as np, traci
import signal
from http.server import HTTPServer, BaseHTTPRequestHandler
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import CONFIG_FILE

PORT = 8888
sim_data = {"vehicles": {}, "stats": {}, "locations": {}, "time": 0, "step": 0}
sumo_lock = threading.Lock()


def cleanup_stale_processes():
    """Kill any stale SUMO or TraCI processes before starting.
    Skips the current process and its ancestors to avoid self-kill."""
    import psutil
    current_pid = os.getpid()
    ancestor_pids = set()
    try:
        p = psutil.Process(current_pid)
        ancestor_pids.add(current_pid)
        while p.ppid():
            ancestor_pids.add(p.ppid())
            p = psutil.Process(p.ppid())
    except Exception:
        ancestor_pids = {current_pid}
    
    # Kill sumo processes
    for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            if proc.info['name'] and 'sumo' in proc.info['name'].lower():
                if proc.pid not in ancestor_pids:
                    proc.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    
    # Kill any Python processes running demo_web or training (but not self)
    for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            if proc.pid in ancestor_pids:
                continue
            cmdline = ' '.join(proc.info['cmdline'] or [])
            if 'demo_web' in cmdline or 'train_city' in cmdline or 'train_local' in cmdline:
                proc.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    
    # Give processes time to die
    time.sleep(1)


def find_available_port(start_port=54040, max_port=54100):
    """Find an available port for TraCI."""
    import socket
    for port in range(start_port, max_port):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(('localhost', port))
                return port
        except OSError:
            continue
    raise RuntimeError(f"No available port found in range {start_port}-{max_port}")

VEHICLE_COLORS = {
    "motorcycle": "#00cc00", "car": "#e03030", "microbus": "#0066ff",
    "bus": "#ff8800", "tempo": "#cc44cc",
}
VEHICLE_LABELS = {
    "motorcycle": "Motorcycle", "car": "Car", "microbus": "Microbus",
    "bus": "Bus", "tempo": "Tempo",
}

# Place names for the controlled TLS (matched via Nominatim reverse geocode)
LOCATION_NAMES = [
    {"id": 0, "zone": "Kathmandu", "name": "Lal Darbar Marg",    "road": "Kamal Pokhari"},
    {"id": 1, "zone": "Kathmandu", "name": "Tripureshwor",       "road": "Tripureshwor Chowk"},
    {"id": 2, "zone": "Kathmandu", "name": "Kumari Marg",        "road": "Tripureshwor"},
    {"id": 3, "zone": "Kathmandu", "name": "Uttar Dhoka",        "road": "Near Durbar Square"},
    {"id": 4, "zone": "Kathmandu", "name": "Sinamangal",         "road": "Airport Area"},
    {"id": 5, "zone": "Bhaktapur", "name": "Lokanthali",         "road": "Nirwachan Chowk"},
    {"id": 6, "zone": "Bhaktapur", "name": "Lokanthali West",    "road": "Nirwachan Chowk"},
    {"id": 7, "zone": "Lalitpur",  "name": "Mitra Marg",         "road": "Lalitpur City"},
    {"id": 8, "zone": "Kathmandu", "name": "Buddhanagar",        "road": "Buddhanagar"},
    {"id": 9, "zone": "Kathmandu", "name": "Ganga Devi Marg",    "road": "Buddhanagar"},
]

ZONE_ORDER = ["Kathmandu", "Lalitpur", "Bhaktapur"]
ZONE_COLORS = {
    "Kathmandu": "#58a6ff", "Lalitpur": "#3fb950", "Bhaktapur": "#d29922",
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/data":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            try:
                with sumo_lock:
                    self.wfile.write(json.dumps(sim_data).encode("utf-8"))
            except (BrokenPipeError, ConnectionResetError):
                pass  # client disconnected
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(self._html().encode("utf-8"))

    def _html(self):
        try:
            _dash_dir = os.path.dirname(os.path.abspath(__file__))
            with open(os.path.join(_dash_dir, "dashboard.html"), encoding="utf-8") as _f:
                return _f.read()
        except Exception:
            return "<h1>dashboard.html not found</h1>"


def get_roads_json(net, tls_ids):
    import sumolib
    roads = []
    # Get ALL edges in the network for full map display
    for edge in net.getEdges():
        try:
            shape = edge.getShape()
            if len(shape) >= 2:
                roads.append([[p[0], p[1]] for p in shape])
        except:
            pass
    return roads


def lonlat(x, y):
    lon = 85.19865 + (x / 27706.06) * (85.481771 - 85.19865)
    lat = 27.434034 + (y / 26255.83) * (27.839400 - 27.434034)
    return lon, lat


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=None)
    parser.add_argument("--steps", type=int, default=3600)
    parser.add_argument("--tls", type=int, default=10)
    parser.add_argument("--port", type=int, default=8888, help="Web server port")
    parser.add_argument("--traciport", type=int, default=None, help="TraCI port (auto-select if not specified)")
    parser.add_argument("--compare", action="store_true", help="Also launch traditional baseline for comparison research")
    parser.add_argument("--trad-port", type=int, default=8890, help="Traditional baseline web port")
    parser.add_argument("--deterministic", action="store_true",
                        help="Use greedy/argmax rollout. WARNING: the trained "
                             "policy collapses under greedy rollout (obs has no "
                             "phase memory); default is stochastic, which is the "
                             "mode the evaluation reports.")
    args = parser.parse_args()

    # Clean up stale processes
    print("Cleaning up stale SUMO processes...")
    cleanup_stale_processes()
    print("Stale processes cleaned.")

    model = None
    if args.model and os.path.exists(args.model):
        from stable_baselines3 import PPO
        model = PPO.load(args.model)

    import sumolib
    from env.sumo_env import NET_FILE, CITY_TLS
    net = sumolib.net.readNet(NET_FILE)

    tls_ids = CITY_TLS[:args.tls]
    all_tls = tls_ids

    roads = get_roads_json(net, all_tls)
    with sumo_lock:
        sim_data["roads"] = roads

    # Compute TLS marker positions (lon/lat)
    tls_points = {}
    for i, tl_id in enumerate(tls_ids):
        try:
            node = net.getNode(tl_id)
            x, y = node.getCoord()
            lon, lat = lonlat(x, y)
            tls_points[tl_id] = {"id": i, "lon": lon, "lat": lat}
        except Exception:
            pass
    with sumo_lock:
        sim_data["tls_points"] = tls_points

    from env.sumo_env import KathmanduTrafficEnv
    env = KathmanduTrafficEnv(tls_ids=tls_ids)
    env.n_tls = len(env.tls_ids)
    env.close()

    # Start web server
    global PORT
    PORT = args.port
    server = HTTPServer(("0.0.0.0", PORT), Handler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    total_steps = args.steps

    # Optionally auto-launch the traditional baseline for comparison research
    # (the dashboard's main view shows the AI system itself; see demo_trad.py)
    trad_proc = None
    if args.compare:
        trad_port = args.trad_port
        try:
            import urllib.request
            urllib.request.urlopen(f"http://localhost:{trad_port}/data", timeout=2)
        except Exception:
            trad_proc = subprocess.Popen(
                [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo_trad.py"),
                 "--port", str(trad_port), "--steps", str(total_steps)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            print(f"  Traditional baseline launched (port {trad_port})")
        else:
            print(f"  Traditional baseline already running (port {trad_port})")

    url = f"http://localhost:{PORT}"
    print(f"\n  Open: {url}\n")

    # Find available TraCI port
    traci_port = args.traciport if args.traciport else find_available_port()
    print(f"Using TraCI port: {traci_port}")
    
    proc = subprocess.Popen(["sumo", "-c", CONFIG_FILE, "--remote-port", str(traci_port),
                              "--no-step-log", "--no-warnings", "true",
                              "--time-to-teleport", "-1", "--seed", "42",
                              "--end", str(total_steps * 5 + 100)])
    # Cold-start net load of the 322MB network can take 60s+ on first run
    # (OS page cache), so wait up to 120s for the TraCI port instead of 30s.
    for attempt in range(240):
        time.sleep(0.5)
        try:
            traci.init(traci_port)
            break
        except Exception:
            if attempt == 239:
                proc.kill()
                print("FAILED: SUMO did not open the TraCI port in 120s")
                return

    for tls_id in env.tls_ids:
        if tls_id in traci.trafficlight.getIDList():
            traci.trafficlight.setPhase(tls_id, 0)

    # Only open the browser once SUMO + TraCI are actually live
    try:
        webbrowser.open(url)
    except Exception:
        pass

    # Track phase duration to enforce MIN_GREEN (same as training env)
    from env.sumo_env import MIN_GREEN
    phase_duration = {tls_id: 0 for tls_id in env.tls_ids}

    step = 0
    cum_arrived = 0
    cum_departed = 0
    try:
        while step < total_steps:
            obs = []
            for tls_id in env.tls_ids:
                tls_obs = []
                if tls_id in traci.trafficlight.getIDList():
                    lanes = traci.trafficlight.getControlledLanes(tls_id)
                    lanes = list(dict.fromkeys(lanes))[:env.lanes_per_tls]
                for lane in lanes:
                    tls_obs.extend([
                        min(traci.lane.getLastStepHaltingNumber(lane) / 50.0, 1.0),
                        min(traci.lane.getWaitingTime(lane) / 300.0, 1.0),
                        min(traci.lane.getLastStepVehicleNumber(lane) / 100.0, 1.0),
                        min(traci.lane.getLastStepMeanSpeed(lane) / 14.0, 1.0),
                    ])
                while len(tls_obs) < env.lanes_per_tls * 4:
                    tls_obs.append(0.0)
                obs.extend(tls_obs[:env.lanes_per_tls * 4])
            obs = np.array(obs, dtype=np.float32)

            if model:
                action, _ = model.predict(obs, deterministic=args.deterministic)
            else:
                action = [np.random.randint(0, env.n_phases) for _ in env.tls_ids]

            for i, tls_id in enumerate(env.tls_ids):
                if tls_id not in traci.trafficlight.getIDList():
                    continue
                desired_phase = int(action[i])
                current_phase = traci.trafficlight.getPhase(tls_id)
                if desired_phase != current_phase and phase_duration[tls_id] >= MIN_GREEN:
                    n_phases = len(traci.trafficlight.getAllProgramLogics(tls_id)[0].phases)
                    traci.trafficlight.setPhase(tls_id, desired_phase % n_phases)
                    phase_duration[tls_id] = 0
                else:
                    phase_duration[tls_id] += 5

            # getDeparted/ArrivedNumber are PER-STEP counts that reset each
            # simulationStep, so accumulate across all 5 substeps for cumulative totals.
            for _ in range(5):
                traci.simulationStep()
                cum_departed += traci.simulation.getDepartedNumber()
                cum_arrived += traci.simulation.getArrivedNumber()
            step += 1

            # Collect per-TLS (per-location) metrics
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
                except:
                    pass

            mean_speed = 0
            if vehicles:
                speeds = [traci.vehicle.getSpeed(v) for v in vehicles[:200]]
                mean_speed = sum(speeds) / len(speeds) if speeds else 0

            all_lons = [v[0] for v in vdata.values()]
            all_lats = [v[1] for v in vdata.values()]
            bounds = None
            if all_lons:
                margin = 0.002
                bounds = [min(all_lons) - margin, max(all_lons) + margin,
                          min(all_lats) - margin, max(all_lats) + margin]

            last_reward = -total_wait / 1000.0
            t = step * 5
            sim_progress = (step / total_steps) * 100

            with sumo_lock:
                sim_data["vehicles"] = vdata
                if bounds:
                    sim_data["vehicles"]["_bounds"] = bounds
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
                    "agent": "PPO (stochastic)" if (model and not args.deterministic)
                             else ("PPO (deterministic)" if model else "Random"),
                    "tls": len(env.tls_ids),
                    "last_reward": round(last_reward, 1),
                    "progress": sim_progress,
                }
                sim_data["time"] = f"{t//60:02d}:{t%60:02d}"
                sim_data["step"] = step

            if step % 50 == 0:
                print(f"  Step {step:>4} | {t//60:02d}:{t%60:02d} | "
                      f"V:{len(vehicles)} H:{halted} | "
                      f"Spd:{mean_speed*3.6:.0f}km/h Wait:{total_wait:.0f}s "
                      f"R:{last_reward:.1f}", flush=True)

    except KeyboardInterrupt:
        print("\nStopped")
    finally:
        traci.close()
        proc.kill()
        server.shutdown()


if __name__ == "__main__":
    main()
