"""
WebSocket live visualization: SUMO corridor -> interactive Leaflet map in the
browser. Mirrors the running simulation (vehicles + traffic lights) in an HTML
page using a WebSocket stream, so it can be shown on a projector for the demo.

Usage:
    python3 scripts/demo_visualize.py                  # fixed-green cycling, loop forever
    python3 scripts/demo_visualize.py --policy random  # random phases
    python3 scripts/demo_visualize.py --policy greedy  # greedy (phase 0) baseline
    python3 scripts/demo_visualize.py --model results/models/ppo_kathmandu.zip  # learned policy
    python3 scripts/demo_visualize.py --port 8890      # custom web port

Then open http://localhost:8890
"""

import argparse
import asyncio
import json
import os
import sys
import threading
import time
import webbrowser

import numpy as np
import sumolib
import traci
from aiohttp import web

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from env.sumo_env import (  # noqa: E402
    KathmanduTrafficEnv, LEGACY_CORRIDOR_TLS as CORRIDOR_TLS, NET_FILE, ROUTE_FILE,
    DELTA_TIME, MIN_GREEN,
)

WEB_PORT = 8890
BBOX_MARGIN = 1500.0  # meters around the corridor for the map extent
DECIMATE = 60.0       # meters between road polyline vertices

state = {"frame": None, "seq": 0}

VEHICLE_COLORS = {
    "motorcycle": "#2ecc71", "car": "#e74c3c", "microbus": "#3498db",
    "bus": "#f39c12", "tempo": "#9b59b6", "bicycle": "#1abc9c",
}
PHASE_COLORS = {"g": "#2ecc71", "G": "#27ae60", "r": "#e74c3c",
                "y": "#f1c40f", "Y": "#e67e22", "o": "#95a5a6"}


def load_geometry():
    """Read the network once and extract the corridor map geometry (lon/lat)."""
    net = sumolib.net.readNet(NET_FILE)

    xs, ys = [], []
    tls_points = {}
    for tls_id in CORRIDOR_TLS:
        node = net.getNode(tls_id)
        x, y = node.getCoord()
        xs.append(x)
        ys.append(y)
        lon, lat = net.convertXY2LonLat(x, y)
        tls_points[tls_id] = {"lon": lon, "lat": lat, "id": tls_id}

    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    center = net.convertXY2LonLat((xmin + xmax) / 2, (ymin + ymax) / 2)

    box = (xmin - BBOX_MARGIN, ymin - BBOX_MARGIN,
           xmax + BBOX_MARGIN, ymax + BBOX_MARGIN)

    roads = []
    for edge in net.getEdges():
        shape = edge.getShape()
        if not shape:
            continue
        exs = [p[0] for p in shape]
        eys = [p[1] for p in shape]
        if (max(exs) < box[0] or min(exs) > box[2] or
                max(eys) < box[1] or min(eys) > box[3]):
            continue
        pts, last = [], None
        for p in shape:
            if last is None or (p[0] - last[0]) ** 2 + (p[1] - last[1]) ** 2 > DECIMATE ** 2:
                pts.append(net.convertXY2LonLat(p[0], p[1]))
                last = p
        if len(pts) >= 2:
            roads.append(pts)

    bounds = [
        net.convertXY2LonLat(box[0], box[1]),
        net.convertXY2LonLat(box[2], box[3]),
    ]
    return {"net": net, "tls_points": tls_points, "roads": roads,
            "center": center, "bounds": bounds, "box_xy": box}


GEO = None


def collect_frame(env, cum_departed, cum_arrived):
    """Snapshot the current SUMO state into a small JSON-able dict."""
    x0, y0, x1, y1 = GEO["box_xy"]

    tls = {}
    for tls_id in env.tls_ids:
        state_str = traci.trafficlight.getRedYellowGreenState(tls_id)
        p = GEO["tls_points"][tls_id]
        tls[tls_id] = {
            "lon": p["lon"], "lat": p["lat"],
            "phase": int(traci.trafficlight.getPhase(tls_id)),
            "green": any(c in "gG" for c in state_str),
            "state": state_str,
        }

    vehicles = {}
    for vid in traci.vehicle.getIDList():
        try:
            x, y = traci.vehicle.getPosition(vid)
            if not (x0 <= x <= x1 and y0 <= y <= y1):
                continue
            vt = traci.vehicle.getTypeID(vid)
            lon, lat = GEO["net"].convertXY2LonLat(x, y)
            speed = traci.vehicle.getSpeed(vid)
            angle = traci.vehicle.getAngle(vid)
            vehicles[vid] = [
                round(lon, 6), round(lat, 6),
                VEHICLE_COLORS.get(vt, "#888888"),
                {"motorcycle": 3, "car": 5, "microbus": 6,
                 "bus": 8, "tempo": 4}.get(vt, 4),
                round(speed, 1), round(angle, 0),
            ]
        except traci.exceptions.TraCIException:
            continue
        if len(vehicles) >= 500:
            break

    total_wait = 0.0
    halted = 0
    speed_sum = 0.0
    speed_n = 0
    for lanes in env._lanes_by_tls.values():
        for lane in lanes:
            total_wait += traci.lane.getWaitingTime(lane)
            halted += traci.lane.getLastStepHaltingNumber(lane)
            s = traci.lane.getLastStepMeanSpeed(lane)
            if s >= 0:
                speed_sum += s
                speed_n += 1

    t = int(traci.simulation.getTime())
    frame = {
        "seq": state["seq"],
        "time": f"{t // 60:02d}:{t % 60:02d}",
        "tls": tls,
        "vehicles": vehicles,
        "stats": {
            "vehicles": len(vehicles),
            "halted": int(halted),
            "wait": round(total_wait, 1),
            "speed": round(speed_sum / max(speed_n, 1), 1),
            "departed": cum_departed,
            "arrived": cum_arrived,
            "reward": round(state["last_reward"], 2),
        },
    }
    return frame


# --------------------------------------------------------------------- policies
def fixed_green_policy(env, step):
    acts = []
    for i, t in enumerate(env.tls_ids):
        g = sorted(env._green_phases.get(t, set(range(4))))
        k = (step // (30 // DELTA_TIME) + i) % len(g)
        acts.append(g[k])
    return np.asarray(acts, dtype=np.int64)


def random_policy(env, step, rng=None):
    if rng is None:
        rng = np.random.default_rng(42)
    return rng.integers(0, env.n_phases, size=env.n_tls)


def greedy_policy(env, step):
    return np.zeros(env.n_tls, dtype=np.int64)


# ------------------------------------------------------------------ aiohttp app
async def websocket_handler(request):
    ws = web.WebSocketResponse(heartbeat=5, max_msg_size=16 * 1024 * 1024)
    await ws.prepare(request)
    try:
        await ws.send_json({"type": "init", **{
            "roads": GEO["roads"],
            "tls_points": GEO["tls_points"],
            "center": GEO["center"],
            "bounds": GEO["bounds"],
            "tls_ids": CORRIDOR_TLS,
        }})
        last = -1
        while True:
            frame = state["frame"]
            if frame is not None and frame["seq"] != last:
                await ws.send_json({"type": "frame", **frame})
                last = frame["seq"]
            await asyncio.sleep(0.4)
    except (asyncio.CancelledError, ConnectionResetError, RuntimeError):
        pass
    return ws


async def index_handler(request):
    return web.Response(text=HTML, content_type="text/html")


def run_server(port):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    app = web.Application()
    app.router.add_get("/", index_handler)
    app.router.add_get("/ws", websocket_handler)
    runner = web.AppRunner(app)
    loop.run_until_complete(runner.setup())
    site = web.TCPSite(runner, "0.0.0.0", port)
    loop.run_until_complete(site.start())
    try:
        loop.run_forever()
    except (KeyboardInterrupt, RuntimeError):
        pass


def main():
    ap = argparse.ArgumentParser(description="WebSocket SUMO -> Leaflet map demo")
    ap.add_argument("--policy", choices=["fixed", "random", "greedy"],
                    default="fixed")
    ap.add_argument("--model", default=None, help="path to a PPO .zip")
    ap.add_argument("--steps", type=int, default=0,
                    help="action steps per episode (0 = loop forever)")
    ap.add_argument("--episode", type=int, default=2000,
                    help="env episode length in sim steps")
    ap.add_argument("--port", type=int, default=WEB_PORT)
    args = ap.parse_args()

    global GEO
    print("Loading network geometry...", flush=True)
    GEO = load_geometry()
    print(f"  corridor center: {GEO['center'][0]:.5f}, {GEO['center'][1]:.5f}")

    model = None
    if args.model and os.path.exists(args.model):
        from stable_baselines3 import PPO
        model = PPO.load(args.model)
        print(f"  model loaded: {args.model}")

    threading.Thread(target=run_server, args=(args.port,), daemon=True).start()
    url = f"http://localhost:{args.port}"
    print(f"\n  Dashboard: {url}\n", flush=True)
    try:
        webbrowser.open(url)
    except Exception:
        pass

    env = KathmanduTrafficEnv(max_steps=args.episode)
    obs, _ = env.reset(seed=1)

    policy_fns = {
        "fixed": fixed_green_policy,
        "random": random_policy,
        "greedy": greedy_policy,
    }
    policy = policy_fns[args.policy]

    step = 0
    cum_departed = cum_arrived = 0
    total_reward = 0.0
    episode = 0
    try:
        while True:
            if args.steps and step >= args.steps:
                step = 0
                obs, _ = env.reset(seed=1 + (episode % 100))
                episode += 1
                total_reward = 0.0
                print("  [episode reset]", flush=True)
                continue

            if model is not None:
                act, _ = model.predict(obs, deterministic=False)
                act = np.asarray(act, dtype=np.int64).reshape(-1)
            else:
                act = policy(env, step)

            obs, r, term, trunc, info = env.step(act)
            total_reward += r
            state["last_reward"] = total_reward / (step + 1)

            cum_departed += traci.simulation.getDepartedNumber()
            cum_arrived += traci.simulation.getArrivedNumber()

            state["frame"] = collect_frame(env, cum_departed, cum_arrived)
            state["seq"] += 1
            step += 1

            if step % 25 == 0:
                print(f"  step {step:5d} | v={state['frame']['stats']['vehicles']} "
                      f"halt={state['frame']['stats']['halted']} "
                      f"reward_avg={state['last_reward']:.2f}", flush=True)

            if term or trunc:
                print("  [episode ended]", flush=True)
                obs, _ = env.reset(seed=1 + (episode % 100))
                episode += 1
                step = 0
                total_reward = 0.0
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        env.close()


HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>Kathmandu Corridor — Live SUMO Demo</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  html, body { margin:0; height:100%; font-family:system-ui,Segoe UI,Roboto,sans-serif; }
  body { display:flex; background:#0d1117; color:#e6edf3; }
  #map { flex:1; height:100%; }
  #side { width:300px; padding:16px; box-sizing:border-box; overflow-y:auto;
          background:#161b22; border-left:1px solid #30363d; }
  #side h1 { font-size:18px; margin:0 0 4px; }
  #side .sub { color:#8b949e; font-size:12px; margin-bottom:16px; }
  .card { background:#0d1117; border:1px solid #30363d; border-radius:8px;
          padding:10px 12px; margin-bottom:10px; }
  .card h3 { margin:0 0 8px; font-size:12px; text-transform:uppercase;
             letter-spacing:.05em; color:#58a6ff; }
  .grid { display:grid; grid-template-columns:1fr 1fr; gap:8px; }
  .kpi { background:#0d1117; border:1px solid #30363d; border-radius:8px;
         padding:8px 10px; }
  .kpi .v { font-size:22px; font-weight:700; }
  .kpi .l { font-size:11px; color:#8b949e; }
  #tls-list { font-size:12px; }
  #tls-list .row { display:flex; justify-content:space-between; padding:3px 0;
                   border-bottom:1px solid #21262d; }
  .dot { display:inline-block; width:10px; height:10px; border-radius:50%;
         margin-right:6px; vertical-align:middle; }
  .badge { padding:1px 7px; border-radius:10px; font-size:11px; font-weight:600; }
  .g { background:#1f6feb; color:#fff; }
</style>
</head>
<body>
<div id="map"></div>
<div id="side">
  <h1>Kathmandu Corridor</h1>
  <div class="sub">12-signal corridor · live from SUMO via WebSocket</div>
  <div class="grid">
    <div class="kpi"><div class="v" id="k-time">--:--</div><div class="l">Sim time</div></div>
    <div class="kpi"><div class="v" id="k-veh">0</div><div class="l">Vehicles</div></div>
    <div class="kpi"><div class="v" id="k-speed">0</div><div class="l">Mean speed km/h</div></div>
    <div class="kpi"><div class="v" id="k-halt">0</div><div class="l">Halted</div></div>
    <div class="kpi"><div class="v" id="k-wait">0</div><div class="l">Lane wait (s)</div></div>
    <div class="kpi"><div class="v" id="k-reward">0</div><div class="l">Avg reward</div></div>
  </div>
  <div class="card" style="margin-top:12px">
    <h3>Traffic signals</h3>
    <div id="tls-list">connecting…</div>
  </div>
</div>

<script>
const map = L.map('map');
L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',
  {maxZoom: 19, attribution: '&copy; OpenStreetMap'}).addTo(map);

let roadLayer = L.layerGroup().addTo(map);
let vehicleLayer = L.layerGroup().addTo(map);
let tlsMarkers = {};
let vehicleMarkers = {};

const ws = new WebSocket(`ws://${location.host}/ws`);

ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.type === 'init') {
    roadLayer.clearLayers();
    for (const pts of msg.roads) {
      L.polyline(pts, {color:'#8b949e', weight:2, opacity:0.55}).addTo(roadLayer);
    }
    for (const [id, p] of Object.entries(msg.tls_points)) {
      const m = L.circleMarker([p.lat, p.lon],
        {radius:9, color:'#fff', weight:1.5, fillColor:'#888', fillOpacity:0.95});
      m.bindTooltip(id.slice(0, 12), {sticky:true});
      m.addTo(map);
      tlsMarkers[id] = m;
    }
    map.fitBounds([[msg.bounds[0][1], msg.bounds[0][0]],
                   [msg.bounds[1][1], msg.bounds[1][0]]]);
  } else if (msg.type === 'frame') {
    document.getElementById('k-time').textContent = msg.time;
    document.getElementById('k-veh').textContent = msg.stats.vehicles;
    document.getElementById('k-speed').textContent = (msg.stats.speed*3.6).toFixed(0);
    document.getElementById('k-halt').textContent = msg.stats.halted;
    document.getElementById('k-wait').textContent = msg.stats.wait;
    document.getElementById('k-reward').textContent = msg.stats.reward.toFixed(2);

    for (const [id, m] of Object.entries(tlsMarkers)) {
      if (msg.tls[id]) {
        m.setStyle({fillColor: msg.tls[id].green ? '#2ecc71' : '#e74c3c'});
        m.setTooltipContent(`${id.slice(0,12)} · ${msg.tls[id].state}`);
      }
    }

    const seen = new Set();
    for (const [vid, v] of Object.entries(msg.vehicles)) {
      seen.add(vid);
      if (vehicleMarkers[vid]) {
        vehicleMarkers[vid].setLatLng([v[1], v[0]]);
        vehicleMarkers[vid].setStyle({fillColor: v[2], radius: v[3]});
      } else {
        vehicleMarkers[vid] = L.circleMarker([v[1], v[0]],
          {radius: v[3], color:'#fff', weight:0.6, fillColor: v[2], fillOpacity:0.9});
        vehicleMarkers[vid].addTo(vehicleLayer);
      }
    }
    for (const vid of Object.keys(vehicleMarkers)) {
      if (!seen.has(vid)) {
        vehicleLayer.removeLayer(vehicleMarkers[vid]);
        delete vehicleMarkers[vid];
      }
    }

    let html = '';
    for (const [id, t] of Object.entries(msg.tls)) {
      const state = t.green ? '<span class="dot" style="background:#2ecc71"></span>GREEN'
                            : '<span class="dot" style="background:#e74c3c"></span>RED';
      html += `<div class="row"><span>${id.slice(0,14)}</span><span>${state}</span></div>`;
    }
    document.getElementById('tls-list').innerHTML = html;
  }
};
ws.onclose = () => document.getElementById('tls-list').innerHTML = 'disconnected';
</script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
