"""
Live web demo — Tinkune -> Tripureshwor adaptive-signal corridor.

Runs the SUMO Kathmandu network restricted to the corridor signals from
``data/corridor.json`` (built by ``scripts/build_corridor.py``), drives them with
a **queue-actuated controller** (longest queue gets green, green holds while its
queue is non-empty, min/max-green + fairness bounds), and serves the live state
to the 3D front-end and the built-in dashboard.

Run:
    python3 scripts/demo_web.py
    python3 scripts/demo_web.py --steps 1200

Endpoints:
    GET /data                      full sim state (JSON, polled ~1 Hz)
    GET /stall_log                 JSONL download of gridlock events
    GET /api/override?tls_id=&state=   ai|manual (manual = fixed-time program)
    GET /api/inflow?tls_id=&rate=      injected vehicles/min on a junction (0-60)
    GET /api/burst?tls_id=&count=      inject `count` vehicles right now on one
                                      junction; tls_id=ALL spreads them across
                                      every corridor entry (a "platoon")
    GET /api/clear                     unclog: drop pending insertions + remove
                                      every vehicle standing still > 90 s
    GET /api/peak?vph=<0..20000>       set the sustained peak-hour demand fed
                                      through the corridor (vehicles/hour; 0=off)
"""

import argparse
import json
import math
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import traci
from traci import constants as _C

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import (  # noqa: E402
    CONFIG_FILE, NET_FILE, DEMO_NET_FILE,
    DELTA_TIME,
    _LANE_SUB_VARS,
    load_corridor_junctions,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ── Vehicle subscription variables ────────────────────────────────────────────
_VEH_SUB_VARS = [
    _C.VAR_POSITION,
    _C.VAR_SPEED,
    _C.VAR_ANGLE,
    _C.VAR_TYPE,
    _C.VAR_LENGTH,
]

# ── Shared sim state (read by the HTTP handler) ───────────────────────────────
# /data  — small, polled ~1 Hz (dynamic only)
# /scene — large, fetched once by the client (road geometry + static markers)
sim_data: dict = {
    "vehicles": {}, "stats": {}, "locations": {}, "time": "00:00",
    "step": 0, "tls_points": {}, "disabled_tls": [],
    "corridor_bounds": None, "inflow": {},
}
scene_data: dict = {"roads": [], "tls_points": {}, "places": [],
                    "landmarks": [], "corridor_bounds": None, "map_centre": None}
_data_lock = threading.Lock()

# ── Per-junction traffic inflow (set from the UI slider) ──────────────────────
_inflow_rates: dict = {}          # junction index (str) -> vehicles per minute
_inflow_lock = threading.Lock()
MAX_INJECTED_ALIVE = 1200         # global cap on live injected vehicles
_injected_alive: set = set()
_inject_seq = {"n": 0}
_route_seq = {"n": 0}             # unique-id counter for runtime-added SUMO routes
_subscribed_vehs: set = set()      # vehicles we hold a TraCI subscription on

# ── Corridor-spanning injection ──────────────────────────────────────────────
# An added vehicle enters at one corridor junction and is routed to a DOWNSTREAM
# corridor exit, so it travels through several junctions instead of "arriving"
# at the first one it crosses.  The routes are computed ONCE at startup
# (findRoute on the 322 MB net is far too slow to call per vehicle).
_corr_entries: dict = {}          # junction idx -> [approach edge ids it can enter on]
_corr_exits: dict = {}            # junction idx -> [exit edge ids valid as a destination]
_corr_routes: dict = {}           # from-junction idx -> [pre-registered SUMO route ids]
_inject_mode = {"v": "corridor"}  # "corridor" (full journey) | "junction" (cross one signal)

# Health-keeping for the injected fleet so the "add vehicles" buttons stay
# responsive and a jam does not silt the corridor up permanently.
_inject_pending_since: dict = {}     # inj vid -> action-step it first failed to insert
_injected_stats = {"pending": 0}    # surfaced to the UI as stats.injected_pending
PENDING_GIVEUP_STEPS = 6            # ~30 s stuck at the entry with no gap -> drop it
INJ_FROZEN_WAIT = 240.0            # an injected vehicle frozen this long -> remove it
CLEARJAM_WAIT = 90.0              # "Clear jam" removes anything stopped this long

# ── Sustained peak-hour demand (9–11 am ≈ 18,000 veh over 2 h) ────────────────
# A background flow fed through the 5 corridor entries, on top of which the
# per-junction sliders and burst buttons still add more.  It self-throttles as
# the corridor backs up so it keeps moving instead of locking solid.
_peak_vph = {"target": 0}          # target vehicles/hour corridor-wide (0 = off)
_peak_stats = {"rate_now": 0.0, "recoveries": 0}
_PEAK_WEIGHTS: dict = {}           # junction idx -> share of the ambient rate
_PEAK_SOFT_HALT = 120.0           # corridor "getting full" — throttle bites hard here
_last_autoclear: dict = {}         # key ("ALL" or junction idx) -> last auto-clear step
_bigq_since: dict = {}             # junction idx -> step its queue first got stuck high
# The stuck band used to start at 30 — above where the Thapathali clusters settle
# (~20-25) under peak demand, so the safety net never fired for them. Lowered so a
# junction held in that band gets its jam head surgically cleared.
_BIGQ_ON, _BIGQ_OFF = 20, 12      # queue enters / leaves the "stuck" band
_STUCK_STEPS = 20                 # a queue stuck > this many action-steps (~1.7 min) is cleared

# ── One-shot vehicle bursts (the "add N vehicles now" buttons) ────────────────
# The HTTP thread only appends requests here; the sim thread drains + injects
# them (TraCI is single-threaded). Each entry is (tls_id_str_or_"ALL"/"CLEAR", count).
_burst_queue: list = []
_burst_lock = threading.Lock()
MAX_BURST = 200                   # per request
# last add/clear outcome, surfaced to the UI (stats.burst_msg / stats.burst_seq)
_burst_msg = {"seq": 0, "text": ""}


def _note_burst(text: str):
    _burst_msg["seq"] += 1
    _burst_msg["text"] = text
    print(f"  [burst] {text}", flush=True)

# ── Stall event log ──────────────────────────────────────────────────────────
# In-memory JSONL log of stall_start / stall_end events per junction. A "stall"
# is: queue > 0 and wait > 200 s AND the queue has not dropped >15% over a
# 5-step window — the green light is not clearing vehicles.
_stall_log: list = []
_stall_state: dict = {}
_stall_log_lock = threading.Lock()

# ── Coordinate transform (set once after sumolib.net.readNet) ─────────────────
_net_ref = None


def lonlat(x: float, y: float):
    """SUMO XY metres -> (lon, lat) using the network's own projection."""
    if _net_ref is not None:
        return _net_ref.convertXY2LonLat(x, y)
    lon = 85.202532 + (x / 27706.06) * (85.479906 - 85.202532)
    lat = 27.602473 + (y / 26255.83) * (27.842250 - 27.602473)
    return lon, lat


VEH_RADIUS = {"motorcycle": 3, "car": 5, "microbus": 6, "bus": 8, "tempo": 4}
_DEMO_VTYPES = ("motorcycle", "car", "microbus", "bus", "tempo")

# When the demo runs on the small corridor net there is no base route file, so
# SUMO has no vType definitions — provide them as an additional-file (copied from
# data/kathmandu.rou.xml).
_DEMO_VTYPE_XML = """<additional>
    <vType id="motorcycle" length="2.50" maxSpeed="15.00" color="green"   accel="2.0" decel="4.0" sigma="0.5"/>
    <vType id="car"        length="5.00" maxSpeed="13.90" color="red"     accel="2.6" decel="4.5" sigma="0.5"/>
    <vType id="microbus"   length="7.00" maxSpeed="11.00" color="blue"    accel="1.5" decel="3.5" sigma="0.5"/>
    <vType id="bus"        length="12.00" maxSpeed="9.00"  color="orange"  accel="1.2" decel="3.0" sigma="0.5"/>
    <vType id="tempo"      length="4.50" maxSpeed="10.00" color="magenta" accel="1.8" decel="3.5" sigma="0.5"/>
</additional>
"""

# ── Kathmandu landmark markers (static map context) ───────────────────────────
KATHMANDU_LANDMARKS = [
    {"name": "Kalanki Chowk",       "zone": "Kathmandu", "node": "2167524505"},
    {"name": "Balkhu Chowk",        "zone": "Kathmandu", "node": "3535737797"},
    {"name": "Kalimati",            "zone": "Kathmandu", "node": "1954433309"},
    {"name": "Tripureshwor",        "zone": "Kathmandu", "node": "5325106862"},
    {"name": "Thapathali",          "zone": "Kathmandu", "node": "8696422711"},
    {"name": "Ratna Park",          "zone": "Kathmandu", "node": "3059108732"},
    {"name": "Bagbazar",            "zone": "Kathmandu", "node": "6994382926"},
    {"name": "Putalisadak",         "zone": "Kathmandu", "node": "1905324304"},
    {"name": "Maitighar",           "zone": "Kathmandu", "node": "6097228890"},
    {"name": "Baneshwor",           "zone": "Kathmandu", "node": "4170147131"},
    {"name": "New Baneshwor",       "zone": "Kathmandu", "node": "3547375979"},
    {"name": "Tinkune",             "zone": "Kathmandu", "node": "1350400401"},
    {"name": "Sinamangal",          "zone": "Kathmandu", "node": "6075342839"},
    {"name": "Gausala",             "zone": "Kathmandu", "node": "2216112322"},
    {"name": "Koteshwor",           "zone": "Kathmandu", "node": "3373842443"},
    {"name": "Jadibuti",            "zone": "Kathmandu", "node": "4104913011"},
    {"name": "Maitighar Mandala",   "zone": "Kathmandu", "node": "6097228890"},
]


# ── HTTP handler ─────────────────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # noqa: A002 (match base signature)
        pass

    def _send(self, code, ctype, body=b"", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_GET(self):
        if self.path == "/data":
            with _data_lock:
                payload = json.dumps(sim_data).encode("utf-8")
            self._send(200, "application/json; charset=utf-8", payload)

        elif self.path == "/scene":
            with _data_lock:
                payload = json.dumps(scene_data).encode("utf-8")
            self._send(200, "application/json; charset=utf-8", payload,
                       {"Cache-Control": "no-cache"})

        elif self.path == "/stall_log":
            with _stall_log_lock:
                lines = "\n".join(json.dumps(e) for e in _stall_log)
            self._send(200, "application/x-ndjson; charset=utf-8",
                       (lines + "\n").encode("utf-8"),
                       {"Content-Disposition": "attachment; filename=stall_log.jsonl"})

        elif self.path.startswith("/api/override"):
            self._handle_override()
            self._send(200, "application/json", b'{"ok":true}')

        elif self.path.startswith("/api/inflow"):
            self._handle_inflow()
            self._send(200, "application/json", b'{"ok":true}')

        elif self.path.startswith("/api/burst"):
            self._handle_burst()
            self._send(200, "application/json", b'{"ok":true}')

        elif self.path.startswith("/api/clear"):
            with _burst_lock:
                _burst_queue.append(("CLEAR", 0))
            self._send(200, "application/json", b'{"ok":true}')

        elif self.path.startswith("/api/peak"):
            try:
                vph = int(float(self._query().get("vph", ["0"])[0]))
                _peak_vph["target"] = max(0, min(20000, vph))
            except Exception:
                pass
            self._send(200, "application/json", b'{"ok":true}')

        else:
            html_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                     "dashboard.html")
            try:
                with open(html_path, encoding="utf-8") as f:
                    body = f.read().encode("utf-8")
            except OSError:
                body = b"<h1>dashboard.html not found</h1>"
            self._send(200, "text/html; charset=utf-8", body,
                       {"Cache-Control": "no-store"})

    def _query(self):
        import urllib.parse
        return urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)

    def _handle_override(self):
        try:
            q = self._query()
            tls_id = q.get("tls_id", [""])[0]
            state = q.get("state", [""])[0]
            if not tls_id:
                return
            with _data_lock:
                disabled = sim_data.get("disabled_tls", [])
                if tls_id == "ALL":
                    sim_data["disabled_tls"] = ["ALL"] if state == "manual" else []
                elif tls_id in disabled:
                    disabled.remove(tls_id)
                elif "ALL" not in disabled:
                    disabled.append(tls_id)
        except Exception:
            pass

    def _handle_inflow(self):
        try:
            q = self._query()
            tls_id = q.get("tls_id", [""])[0]
            rate = float(q.get("rate", ["0"])[0])
            if tls_id == "":
                return
            rate = max(0.0, min(60.0, rate))
            with _inflow_lock:
                _inflow_rates[str(tls_id)] = rate
            with _data_lock:
                sim_data.setdefault("inflow", {})[str(tls_id)] = rate
        except Exception:
            pass

    def _handle_burst(self):
        """Queue an immediate one-shot injection; the sim thread does the work."""
        try:
            q = self._query()
            tls_id = q.get("tls_id", [""])[0]
            count = int(float(q.get("count", ["0"])[0]))
            if tls_id == "" or count <= 0:
                return
            count = min(count, MAX_BURST)
            with _burst_lock:
                _burst_queue.append((str(tls_id), count))
        except Exception:
            pass


# ── Port / process helpers ───────────────────────────────────────────────────
def _find_free_port(start: int = 54040, end: int = 54200) -> int:
    for port in range(start, end):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("localhost", port))
                return port
        except OSError:
            continue
    raise RuntimeError(f"No free port in {start}-{end}")


def _cleanup_stale_sumo():
    try:
        import psutil
    except ImportError:
        return
    me = os.getpid()
    ancestors = {me}
    try:
        p = psutil.Process(me)
        while p.ppid():
            ancestors.add(p.ppid())
            p = psutil.Process(p.ppid())
    except Exception:
        pass
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            if proc.pid not in ancestors and "sumo" in (proc.info["name"] or "").lower():
                proc.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    time.sleep(0.8)


# ── Road geometry, clipped to the corridor bounding box ──────────────────────
def _build_roads_json(net, bounds: dict, margin_m: float = 160.0) -> list:
    """Road shapes as [lon, lat] polylines, only those touching the corridor box."""
    (x0, y0) = net.convertLonLat2XY(bounds["min_lon"], bounds["min_lat"])
    (x1, y1) = net.convertLonLat2XY(bounds["max_lon"], bounds["max_lat"])
    minx, maxx = min(x0, x1) - margin_m, max(x0, x1) + margin_m
    miny, maxy = min(y0, y1) - margin_m, max(y0, y1) + margin_m

    roads = []
    for edge in net.getEdges():
        if edge.getID().startswith(":"):
            continue
        shape = edge.getShape()
        if len(shape) < 2:
            continue
        if not any(minx <= x <= maxx and miny <= y <= maxy for x, y in shape):
            continue
        roads.append([list(net.convertXY2LonLat(x, y)) for x, y in shape])
    return roads


# ── Queue-actuated signal controller ────────────────────────────────────────
class QueueActuatedController:
    """Corridor-priority actuated control.

    Each junction cycles a *small* set of stages (the through / corridor phase
    plus its 1-2 busiest cross phases) rather than every green phase in the SUMO
    program — a 7-phase mega-junction otherwise thrashes and gridlocks under
    saturation.  The corridor phase is the rest state: cross phases are only
    served when they have real demand, and control returns to the corridor as
    soon as a cross queue clears.  A junction the stall detector flags is forced
    into a fixed corridor<->cross alternation until it drains.

    Owns the TraCI lane/TLS subscriptions the metrics loop also reads from.
    """

    MIN_GREEN = 12.0          # s — every green runs at least this long
    MAX_GREEN_CORRIDOR = 45.0 # s — cap on a corridor (through) green
    MAX_GREEN_CROSS = 22.0    # s — cap on a cross-street green
    CALL_THRESH = 3           # queued vehicles needed to "call" a stage
    PREEMPT_CROSS = 12        # cross queue that interrupts a running corridor green
    CLEARED_Q = 1             # a stage's queue at/below this counts as cleared
    RECOVER_CORRIDOR_S = 28.0 # forced corridor green during stall recovery
    RECOVER_CROSS_S = 16.0    # forced cross green during stall recovery
    RECOVER_STEPS = 24        # how many action steps a recovery lasts (~120 s)
    HOLD = 100000.0           # setPhaseDuration "hold indefinitely" sentinel

    def __init__(self, junctions: list, clearance: bool = True,
                 min_service: bool = False, starve_s: float = 90.0,
                 smart_recovery: bool = True, corridor_align: bool = True):
        self.junctions = junctions
        self.by_idx = {j["idx"]: j for j in junctions}
        self.tls_ids = [j["tls_id"] for j in junctions]
        self.idx_of = {j["tls_id"]: j["idx"] for j in junctions}
        # Bug 1: insert an all-red clearance step before switching between two
        # conflicting greens at a junction that has no dedicated yellow phase.
        self.clearance = clearance
        # Bug 2: force-serve any stage not served for > starve_s while it has a
        # queue, so a movement that never reaches CALL_THRESH can't starve.
        self.min_service = min_service
        # Bug 7: during stall recovery, round-robin only through stages that
        # actually have a queue (worst first) instead of every stage blindly —
        # the blind cycle holds the jammed approach red while empty cross phases
        # get 16-28 s of green each.
        self.smart_recovery = smart_recovery
        # Bug 8: corridor.json marks the EW phases as corridor_phases, but the
        # Maitighar->Tripureshwor leg runs N-S — so the controller was giving
        # 45 s "corridor" green to an empty phase and 22 s "cross" green to the
        # jammed corridor movement. Re-derive the corridor phase per junction
        # from the geometry (bearing toward its corridor neighbours).
        self.corridor_align = corridor_align
        self.starve_steps = max(1, math.ceil(starve_s / DELTA_TIME))

        self._lanes_by_tls: dict = {}      # tls -> [controlled lanes] (metrics)
        self._phase_lanes: dict = {}       # tls -> {phase -> {incoming lane ids}}
        self._green_phases: dict = {}      # tls -> {green phase idx}
        self._corridor_phases: dict = {}   # tls -> {green phase idx on the EW axis}
        self._allred_state: dict = {}      # tls -> "rrrr…" state string (clearance)
        self._program: dict = {}           # tls -> SUMO program id (to restore after clearance)
        self._clearance_active: set = set()  # tls currently held on the all-red override
        self._phase_axis: dict = {}        # tls -> {phase idx -> "EW"|"NS"}
        self._yellow_after: dict = {}      # tls -> {green idx -> yellow idx}
        self._stages: dict = {}            # tls -> [corridor phase, cross phase, ...]
        self._last_served: dict = {}       # tls -> {stage -> action step last committed green}
        self._phase: dict = {}             # tls -> current phase idx (our view)
        self._elapsed: dict = {}           # tls -> seconds in current green
        self._mode: dict = {}              # tls -> "green" | "yellow"
        self._pending: dict = {}           # tls -> green idx to apply after yellow
        self._recover_until: dict = {}     # tls -> action step recovery ends
        self._reason: dict = {}            # tls -> human-readable last decision
        self._step: int = 0                # action-step counter

        # ── AI-safety counters (surfaced to the dashboard "Safety" tab) ──
        self.n_clearance = 0               # all-red clearance steps inserted
        self.n_min_service = 0             # starved-phase force-serves
        self.n_recovery = 0               # stall-recovery cycles entered

    @staticmethod
    def _bearing(alon, alat, blon, blat):
        """Compass bearing a->b, degrees, 0=N 90=E."""
        dlon = math.radians(blon - alon)
        la, lb = math.radians(alat), math.radians(blat)
        y = math.sin(dlon) * math.cos(lb)
        x = math.cos(la) * math.sin(lb) - math.sin(la) * math.cos(lb) * math.cos(dlon)
        return math.degrees(math.atan2(y, x)) % 360.0

    @staticmethod
    def _ang_diff(a, b):
        d = abs(a - b) % 360.0
        return min(d, 360.0 - d)

    def subscribe(self):
        valid_tls = set(traci.trafficlight.getIDList())
        valid_lanes = set(traci.lane.getIDList())

        # Bug 8: the bearing(s) along which corridor traffic reaches each junction
        # — i.e. from its previous / next corridor neighbour toward it.
        _order = sorted(self.junctions, key=lambda jj: jj["idx"])
        _corr_bearings: dict = {}
        for k, jj in enumerate(_order):
            bs = []
            if k > 0:
                p = _order[k - 1]
                bs.append(self._bearing(p["lon"], p["lat"], jj["lon"], jj["lat"]))
            if k < len(_order) - 1:
                n = _order[k + 1]
                bs.append(self._bearing(n["lon"], n["lat"], jj["lon"], jj["lat"]))
            _corr_bearings[jj["idx"]] = bs

        for j in self.junctions:
            tid = j["tls_id"]
            if tid not in valid_tls:
                print(f"[warn] TLS {tid} ({j['name']}) not in network — skipped")
                continue
            logic = traci.trafficlight.getAllProgramLogics(tid)[0]
            phases = logic.phases
            links = traci.trafficlight.getControlledLinks(tid)
            lanes = list(dict.fromkeys(traci.trafficlight.getControlledLanes(tid)))
            self._lanes_by_tls[tid] = lanes

            greens, plane = set(), {}
            for pi, ph in enumerate(phases):
                st = ph.state
                if any(c in "gG" for c in st):
                    greens.add(pi)
                served = set()
                for li, ch in enumerate(st):
                    if ch in "gG" and li < len(links) and links[li]:
                        served.add(links[li][0][0])
                plane[pi] = served
            self._green_phases[tid] = greens
            self._phase_lanes[tid] = plane
            self._allred_state[tid] = "r" * len(phases[0].state)
            self._program[tid] = logic.programID

            axis_json = {int(k): v for k, v in j.get("phase_axis", {}).items()}
            self._phase_axis[tid] = axis_json

            # Bug 8: re-derive the corridor phase(s) from geometry — the green
            # phase(s) whose served approaches travel roughly along the corridor
            # axis at this junction (within 40 deg of a neighbour bearing).
            cj = set()
            cbrgs = _corr_bearings.get(j["idx"], [])
            if self.corridor_align and cbrgs:
                def _lane_bearing(ln):
                    try:
                        sh = traci.lane.getShape(ln)
                    except traci.TraCIException:
                        return None
                    if not sh or len(sh) < 2 or sh[-1] == sh[-2]:
                        return None
                    (x1, y1), (x2, y2) = sh[-2], sh[-1]        # SUMO: x=E, y=N
                    return math.degrees(math.atan2(x2 - x1, y2 - y1)) % 360.0
                for g in greens:
                    brs = [b for b in (_lane_bearing(ln) for ln in plane.get(g, ()))
                           if b is not None]
                    if not brs:
                        continue
                    sx = sum(math.sin(math.radians(b)) for b in brs)
                    cx = sum(math.cos(math.radians(b)) for b in brs)
                    pbrg = math.degrees(math.atan2(sx, cx)) % 360.0
                    if any(self._ang_diff(pbrg, cb) <= 40.0 for cb in cbrgs):
                        cj.add(g)

            geo_cj = set(cj)
            if not cj:
                cj = set(j.get("corridor_phases", [])) & greens
            if not cj:
                # corridor_phases is [] in corridor.json for the fused signals
                # (New Baneshwor idx 2, Ring Rd East idx 0). Falling back to the
                # whole green set makes signal_state report "green" for every
                # phase (Bug 1) — instead pick the SINGLE green phase whose served
                # approaches best overlap this junction's approach edges.
                appr = set(j.get("approach_edges", []))
                if appr:
                    def _ovl(g):
                        return len({ln.rsplit("_", 1)[0]
                                    for ln in plane.get(g, ())} & appr)
                    best = max(greens, key=_ovl, default=None)
                    if best is not None and _ovl(best):
                        cj = {best}
            self._corridor_phases[tid] = cj or greens
            if os.environ.get("DEMO_DEBUG"):
                print(f"  [corridor-phase] {j['idx']} {j['name']}: "
                      f"geo={sorted(geo_cj) or '-'}  json={j.get('corridor_phases')}  "
                      f"-> {sorted(self._corridor_phases[tid])}", flush=True)

            jya = {int(k): v for k, v in j.get("yellow_after", {}).items()}
            ya = {}
            for g in greens:
                cand = jya.get(g, (g + 1) % len(phases))
                st = phases[cand].state
                if ("y" in st or "Y" in st) and not any(c in "gG" for c in st):
                    ya[g] = cand
            self._yellow_after[tid] = ya

            # Stage set: a *minimal* set of green phases whose served approaches
            # cover EVERY controlled approach (greedy set-cover), seeded with the
            # busiest corridor phase.  Cycling only a hand-picked few starves the
            # uncovered movements and gridlocks the junction; cycling all 7 of a
            # mega-junction's phases thrashes.  Set-cover gives the happy medium
            # (typically 2-4 stages) while still serving everyone.
            def nlanes(p):
                return len(plane.get(p, ()))
            corr = self._corridor_phases[tid]
            corridor_stage = max(corr or greens, key=nlanes)
            need = set().union(*(plane.get(g, set()) for g in greens))
            stages = [corridor_stage]
            covered = set(plane.get(corridor_stage, set()))
            pool = [g for g in greens if g != corridor_stage]
            while covered < need and pool and len(stages) < 6:
                nxt = max(pool, key=lambda g: len(plane.get(g, set()) - covered))
                if not (plane.get(nxt, set()) - covered):
                    break
                stages.append(nxt)
                covered |= plane.get(nxt, set())
                pool.remove(nxt)
            self._stages[tid] = stages

            cur = self._stages[tid][0]
            traci.trafficlight.setPhase(tid, cur)
            traci.trafficlight.setPhaseDuration(tid, self.HOLD)
            self._phase[tid] = cur
            self._elapsed[tid] = 0.0
            self._mode[tid] = "green"
            self._pending[tid] = None
            self._recover_until[tid] = 0
            self._reason[tid] = "init"
            self._last_served[tid] = {s: 0 for s in stages}   # Bug 2: min-service timer

            # + LAST_STEP_VEHICLE_ID_LIST so the metrics loop can count vehicles
            #   that leave the approach lanes (real pass-through throughput).
            lane_vars = list(_LANE_SUB_VARS) + [_C.LAST_STEP_VEHICLE_ID_LIST]
            for lane in lanes:
                if lane in valid_lanes:
                    traci.lane.subscribe(lane, lane_vars)

    # -- queue helpers -------------------------------------------------------
    def _lane_halt(self, lane: str) -> float:
        r = traci.lane.getSubscriptionResults(lane) or {}
        return r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)

    def _queue_by_phase(self, tid: str) -> dict:
        return {
            pi: sum(self._lane_halt(ln) for ln in lanes)
            for pi, lanes in self._phase_lanes[tid].items()
        }

    # -- per-step control --------------------------------------------------
    def step(self):
        self._step += 1
        with _data_lock:
            disabled = list(sim_data.get("disabled_tls", []))
            active_stalls = dict(sim_data.get("active_stalls", {}))
        glob = "ALL" in disabled
        if os.environ.get("DEMO_DEBUG"):
            print(f"  [ctl] disabled={disabled} glob={glob}", flush=True)
        for tid in self._lanes_by_tls:
            if glob or tid in disabled:
                self._free_run(tid)
                continue
            # a junction the stall detector flagged -> forced recovery cycle
            if (active_stalls.get(str(self.idx_of.get(tid)))
                    and self._recover_until.get(tid, 0) <= self._step):
                self._recover_until[tid] = self._step + self.RECOVER_STEPS
                self.n_recovery += 1
            self._control(tid)
            if os.environ.get("DEMO_DEBUG"):
                q = self._queue_by_phase(tid)
                st = self._stages.get(tid, [])
                print(f"  [ctl] {self.idx_of.get(tid)} stages={st} "
                      f"cur={self._phase[tid]} mode={self._mode[tid]} "
                      f"q={{{', '.join(f'{p}:{q.get(p,0):.0f}' for p in st)}}} "
                      f"— {self._reason.get(tid)}", flush=True)

    def _restore_program(self, tid: str):
        """Undo a Bug-1 all-red clearance: setRedYellowGreenState puts the TLS on
        an anonymous single-phase program, so the original multi-phase program
        must be reselected before setPhase() can address a real phase index."""
        if tid in self._clearance_active:
            traci.trafficlight.setProgram(tid, self._program[tid])
            self._clearance_active.discard(tid)

    def _free_run(self, tid: str):
        """Manual override — let SUMO's own fixed-time program advance."""
        self._restore_program(tid)
        traci.trafficlight.setPhaseDuration(tid, 3)
        self._phase[tid] = int(traci.trafficlight.getPhase(tid))
        self._mode[tid] = "green" if self._phase[tid] in self._green_phases[tid] else "yellow"
        self._reason[tid] = "manual override — fixed-time"

    def _commit_green(self, tid: str, g: int):
        self._restore_program(tid)
        traci.trafficlight.setPhase(tid, g)
        traci.trafficlight.setPhaseDuration(tid, self.HOLD)
        self._phase[tid] = g
        self._elapsed[tid] = 0.0
        self._mode[tid] = "green"
        self._pending[tid] = None
        self._last_served.setdefault(tid, {})[g] = self._step   # Bug 2

    def _hold(self, tid: str, reason: str):
        traci.trafficlight.setPhase(tid, self._phase[tid])
        traci.trafficlight.setPhaseDuration(tid, self.HOLD)
        self._reason[tid] = reason

    def _switch(self, tid: str, nxt: int, reason: str):
        self._reason[tid] = reason
        ya = self._yellow_after[tid].get(self._phase[tid])
        if ya is None:                       # no dedicated yellow (e.g. Maitighar)
            if self.clearance:
                # Bug 1: the fused transition phases keep a slip-lane 'g', so
                # build_corridor.py never recorded a yellow_after entry for this
                # green. Hold one action-step of all-red as an unconditional
                # clearance instead of an instant green -> conflicting-green.
                # _control's "yellow" branch commits self._pending next tick.
                traci.trafficlight.setRedYellowGreenState(tid, self._allred_state[tid])
                traci.trafficlight.setPhaseDuration(tid, self.HOLD)
                self._clearance_active.add(tid)
                self.n_clearance += 1
                self._pending[tid] = nxt
                self._mode[tid] = "yellow"
                self._phase[tid] = -1        # sentinel: no real phase mid-clearance
                return
            self._commit_green(tid, nxt)
            return
        traci.trafficlight.setPhase(tid, ya)
        traci.trafficlight.setPhaseDuration(tid, self.HOLD)  # one action-step of amber
        self._pending[tid] = nxt
        self._mode[tid] = "yellow"
        self._phase[tid] = ya

    def _control(self, tid: str):
        stages = self._stages.get(tid) or sorted(self._green_phases[tid])
        if not stages:
            return

        if self._mode[tid] == "yellow":
            self._commit_green(tid, self._pending[tid]
                               if self._pending[tid] is not None else stages[0])
            return

        cur = self._phase[tid]
        self._elapsed[tid] += DELTA_TIME
        el = self._elapsed[tid]
        q = self._queue_by_phase(tid)
        corridor_p = stages[0]
        on_corridor = (cur == corridor_p)
        cur_q = q.get(cur, 0.0)
        cur_i = stages.index(cur) if cur in stages else 0

        # next stage after `cur` (cyclic) that has a queue call; corridor if none
        def next_called():
            for k in range(1, len(stages) + 1):
                p = stages[(cur_i + k) % len(stages)]
                if p != cur and q.get(p, 0.0) >= self.CALL_THRESH:
                    return p
            return corridor_p if corridor_p != cur else None

        # ── stall recovery: round-robin flush ──
        if self._step < self._recover_until.get(tid, 0):
            span = self.RECOVER_CORRIDOR_S if on_corridor else self.RECOVER_CROSS_S
            if el >= span and len(stages) > 1:
                if self.smart_recovery:
                    # Bug 7: rotate to the most backed-up OTHER stage, but only
                    # if it has a real queue. If `cur` is still jammed and
                    # nothing else is queued, keep serving `cur` — never hand
                    # green to an empty approach while `cur` is jammed.
                    others = [p for p in stages if p != cur]
                    called = [p for p in others if q.get(p, 0.0) >= self.CALL_THRESH]
                    if not called and cur_q <= self.CLEARED_Q:
                        # `cur` has drained too — move to whatever has the most
                        # cars rather than sit on an empty green.
                        called = [p for p in others if q.get(p, 0.0) > self.CLEARED_Q]
                    if called:
                        nxt = max(called, key=lambda p: q.get(p, 0.0))
                        return self._switch(tid, nxt,
                                            f"recovery — flush phase {nxt} (q {q.get(nxt, 0):.0f})")
                    return self._hold(tid, f"recovery — flushing {cur_q:.0f} (sole demand)")
                return self._switch(tid, stages[(cur_i + 1) % len(stages)],
                                    "recovery — round-robin flush")
            return self._hold(tid, "recovery — flushing")

        if el < self.MIN_GREEN:
            return self._hold(tid, "min-green")

        # ── Bug 2: minimum-service fallback ──
        # A stage whose queue never reaches CALL_THRESH is never picked by
        # next_called() and can starve forever. If any stage has gone unserved
        # for longer than starve_steps while it still has a queue, force it.
        if self.min_service:
            starved = [s for s in stages
                       if s != cur
                       and self._step - self._last_served[tid].get(s, 0) >= self.starve_steps
                       and q.get(s, 0.0) > 0]
            if starved and self._mode[tid] == "green":
                self.n_min_service += 1
                return self._switch(tid, starved[0],
                                    f"min-service → phase {starved[0]}")

        max_g = self.MAX_GREEN_CORRIDOR if on_corridor else self.MAX_GREEN_CROSS

        # current stage drained -> hand to the next stage that has demand
        if cur_q <= self.CLEARED_Q:
            nxt = next_called()
            if nxt is not None:
                return self._switch(tid, nxt, f"cleared → phase {nxt} (q {q.get(nxt, 0):.0f})")
            return self._hold(tid, "green — no demand elsewhere")

        # still queued but out of time -> rotate on to the next calling stage
        if el >= max_g:
            nxt = next_called()
            if nxt is not None and nxt != cur:
                return self._switch(tid, nxt, f"max-green → phase {nxt}")
            return self._hold(tid, f"max-green — {cur_q:.0f} queued, sole demand")

        # a cross stage is badly backed up while the corridor runs -> preempt
        if on_corridor:
            worst = max(stages[1:], key=lambda p: q.get(p, 0.0), default=None)
            if worst is not None and q.get(worst, 0.0) >= self.PREEMPT_CROSS:
                return self._switch(tid, worst,
                                    f"preempt → phase {worst} (q {q.get(worst, 0):.0f})")

        return self._hold(tid, f"serving {cur_q:.0f} queued")

    # -- display state ----------------------------------------------------
    def green_approach_edges(self, tid: str) -> set:
        """Edge ids whose movement is green in the current phase (empty on amber)."""
        if self._mode.get(tid) != "green":
            return set()
        lanes = self._phase_lanes.get(tid, {}).get(self._phase.get(tid), set())
        return {ln.rsplit("_", 1)[0] for ln in lanes if not ln.startswith(":")}

    def signal_state(self, tid: str, q_by_phase: dict) -> dict:
        """What the traffic-light widgets should show for this junction."""
        cur = self._phase[tid]
        mode = self._mode[tid]
        corridor = self._corridor_phases[tid]
        stages = self._stages.get(tid) or sorted(self._green_phases[tid])
        recovering = self._step < self._recover_until.get(tid, 0)

        if mode == "yellow":
            overall = "yellow"
        elif cur in corridor:
            overall = "green"          # corridor is flowing
        else:
            overall = "red"            # cross-street phase — corridor stopped

        groups = []
        for g in stages:
            if mode == "yellow" and g == self._pending[tid]:
                gstate = "yellow"
            elif mode == "green" and g == cur:
                gstate = "green"
            else:
                gstate = "red"
            groups.append({
                "phase": g,
                "axis": self._phase_axis[tid].get(g, "EW"),
                "queue": int(round(q_by_phase.get(g, 0.0))),
                "state": gstate,
            })

        elapsed = self._elapsed[tid]
        on_corridor = cur == (stages[0] if stages else cur)
        max_g = self.MAX_GREEN_CORRIDOR if on_corridor else self.MAX_GREEN_CROSS
        if mode == "yellow":
            tts = 0
        elif elapsed < self.MIN_GREEN:
            tts = int(self.MIN_GREEN - elapsed)
        elif q_by_phase.get(cur, 0.0) <= self.CLEARED_Q:
            tts = 0
        else:
            tts = int(max(0.0, max_g - elapsed))

        return {
            "signal": overall,
            "served_phase": cur,
            "phase_elapsed": round(elapsed, 1),
            "time_to_switch": tts,
            "phase_groups": groups,
            "recovering": recovering,
            "switch_reason": self._reason.get(tid, ""),
        }

    # -- AI-safety telemetry --------------------------------------------------
    def safety_state(self, disabled: list) -> dict:
        """The controller's guardrail envelope + live intervention counts, for
        the dashboard 'AI Safety' tab."""
        glob = "ALL" in (disabled or [])
        clearing = sorted(self.idx_of[t] for t in self._clearance_active
                          if t in self.idx_of)
        recovering = sorted(self.idx_of[t] for t in self._lanes_by_tls
                            if self._step < self._recover_until.get(t, 0))
        manual = sorted(self.idx_of[t] for t in self._lanes_by_tls
                        if glob or t in (disabled or []))
        return {
            "mode": "manual" if (glob or manual) else "adaptive",
            "manual_junctions": manual,
            "clearing_junctions": clearing,
            "recovering_junctions": recovering,
            # always-on constraints (the "safety envelope")
            "envelope": {
                "min_green_s": self.MIN_GREEN,
                "max_green_corridor_s": self.MAX_GREEN_CORRIDOR,
                "max_green_cross_s": self.MAX_GREEN_CROSS,
                "all_red_clearance": bool(self.clearance),
                "min_service": bool(self.min_service),
                "starve_guard_s": self.starve_steps * DELTA_TIME,
                "demand_aware_recovery": bool(self.smart_recovery),
            },
            # cumulative interventions this run
            "counts": {
                "clearance_steps": self.n_clearance,
                "min_service": self.n_min_service,
                "recovery_cycles": self.n_recovery,
            },
        }


# ── Vehicle injection (inflow sliders + one-shot bursts + peak demand) ───────
def _weighted_idx(weights: list) -> int:
    r = np.random.random() * (sum(weights) or 1.0)
    acc = 0.0
    for i, w in enumerate(weights):
        acc += w
        if r <= acc:
            return i
    return len(weights) - 1


def _route_id(route_cache: dict, key, in_e: str, out_e: str):
    """Get or create a SUMO route id for the shortest path in_e -> out_e.
    Returns the id string, or False if no route exists on the network."""
    rid = route_cache.get(key, None)
    if rid is not None:
        return rid                       # cached id string, or cached False
    try:
        edges = traci.simulation.findRoute(in_e, out_e).edges
    except traci.TraCIException:
        edges = None
    if not edges:
        route_cache[key] = False
        return False
    _route_seq["n"] += 1
    rid = f"inj_{_route_seq['n']}"
    try:
        traci.route.add(rid, edges)
    except traci.TraCIException:
        route_cache[key] = False
        return False
    route_cache[key] = rid
    return rid


def _spans_corridor(edges, from_idx: int, to_idx: int) -> bool:
    """True if a route really passes an intermediate corridor junction (or the
    two junctions are adjacent, so a 2-junction span is implicit) — guards
    against a shortest path that bypasses the corridor entirely."""
    lo, hi = sorted((from_idx, to_idx))
    if hi - lo < 2:
        return True
    es = set(edges)
    for k in _corr_exits:
        if lo < k < hi and (es & set(_corr_entries.get(k, ()))
                            or es & set(_corr_exits.get(k, ()))):
            return True
    return False


def _build_corridor_routes(junctions: list):
    """One-time: for every corridor junction, compute a handful of validated
    multi-junction journeys that ENTER there and exit at a downstream junction,
    register them as SUMO routes, and store the ids.  Done once because
    ``traci.simulation.findRoute`` on this 322 MB net is ~30 ms a call — far too
    slow to run per injected vehicle."""
    idxs = sorted(_corr_entries)
    total = 0
    for fi in idxs:
        entries = _corr_entries.get(fi) or []
        rids: list = []
        for ti in idxs:
            if ti == fi or not _corr_exits.get(ti):
                continue
            got = 0
            for in_e in entries[:4]:                       # a few entry approaches
                if got >= 2:
                    break
                for out_e in _corr_exits[ti][:4]:          # a few exits at the destination
                    try:
                        edges = traci.simulation.findRoute(in_e, out_e).edges
                    except traci.TraCIException:
                        edges = None
                    if (not edges or len(edges) < 3
                            or not _spans_corridor(edges, fi, ti)):
                        continue
                    _route_seq["n"] += 1
                    rid = f"corr_{_route_seq['n']}"
                    try:
                        traci.route.add(rid, edges)
                    except traci.TraCIException:
                        continue
                    # weight longer journeys more heavily
                    rids += [rid] * (1 + abs(ti - fi))
                    got += 1
                    break
        _corr_routes[fi] = rids
        total += len(set(rids))
        if os.environ.get("DEMO_DEBUG"):
            names = {j["idx"]: j["name"] for j in junctions}
            print(f"  [route] from {names.get(fi, fi)}: {len(set(rids))} journeys", flush=True)
    print(f"[inject] {total} corridor journeys pre-computed "
          f"({sum(1 for v in _corr_routes.values() if not v)} junctions with none)")


def _corridor_route_id(from_idx):
    """Pick a pre-built multi-junction route id starting at ``from_idx``; None if
    there are none (caller falls back to the single-junction route)."""
    rids = _corr_routes.get(from_idx)
    if not rids:
        return None
    return rids[np.random.randint(len(rids))]


def _spawn_on_junction(j: dict, n: int, vtypes: list, route_cache: dict) -> int:
    """Add up to ``n`` vehicles that enter at junction ``j``.

    In "corridor" mode (default) each vehicle is routed through several
    downstream junctions to a corridor exit — a real journey; in "junction" mode
    it just crosses ``j`` (the old behaviour, for stress-testing one signal).
    Returns the number actually added.
    """
    idx = j.get("idx")
    short_routes = j.get("inject_routes") or []
    if n <= 0:
        return 0
    added = 0
    for _ in range(int(n)):
        if len(_injected_alive) >= MAX_INJECTED_ALIVE:
            break
        rid = None
        if _inject_mode["v"] == "corridor":
            rid = _corridor_route_id(idx)
        if rid is None and short_routes:          # junction mode, or corridor routing failed
            in_e, out_e = short_routes[np.random.randint(len(short_routes))]
            rid = _route_id(route_cache, (in_e, out_e), in_e, out_e)
        if not rid:                               # None or False
            continue
        _inject_seq["n"] += 1
        vid = f"inj{_inject_seq['n']}"
        vt = vtypes[np.random.randint(len(vtypes))] if vtypes else "car"
        try:
            # departPos="last" + departSpeed="0": drop the vehicle in behind
            # whatever is already on the entry edge (join the back of the queue).
            # This is the most reliable insertion under congestion — it only
            # needs one car-length of room, so bursts actually reach the road
            # instead of sitting "pending insertion" invisibly.
            traci.vehicle.add(vid, rid, typeID=vt, departLane="best",
                              departPos="last", departSpeed="0")
            _injected_alive.add(vid)
            added += 1
        except traci.TraCIException:
            pass
    return added


def _inject_traffic(controller: QueueActuatedController, vtypes: list,
                    route_cache: dict):
    with _inflow_lock:
        rates = {k: v for k, v in _inflow_rates.items() if v > 0}
    if not rates:
        return

    for idx_str, rate in rates.items():
        try:
            j = controller.by_idx.get(int(idx_str))
        except ValueError:
            continue
        if not j:
            continue
        expected = rate / 60.0 * DELTA_TIME
        n = int(expected) + (1 if np.random.random() < (expected % 1.0) else 0)
        _spawn_on_junction(j, n, vtypes, route_cache)


def _junction_queues() -> dict:
    with _data_lock:
        locs = sim_data.get("locations", {})
        return {int(k): v.get("queue", 0) for k, v in locs.items()}


def _ambient_inject(controller: QueueActuatedController, vtypes: list,
                    route_cache: dict, prev_halted: int, prev_onroad: int,
                    prev_speed_kmh: float):
    """Feed the sustained peak-hour flow through the corridor entries.  Throttled
    several ways so corridor-spanning journeys can't pile up without bound:
      * a hard occupancy cap (scaled by the slider) — inject nothing above it;
      * a ramp-meter on the standing-queue count and on the mean crawl speed;
      * per junction — an entry that is already queued gets little or nothing.
    """
    target = _peak_vph["target"]
    if target <= 0:
        _peak_stats["rate_now"] = 0.0
        return
    # occupancy cap: slider 0..12000 -> ~90..320 vehicles allowed in the corridor
    cap = 90 + int(min(1.0, target / 12000.0) * 230)
    if prev_onroad >= cap:
        _peak_stats["rate_now"] = 0.0
        return
    load = min(1.8, prev_halted / _PEAK_SOFT_HALT)
    spd_f = 1.0 if prev_speed_kmh >= 16 else max(0.12, (prev_speed_kmh - 5.0) / 11.0)
    factor = max(0.10, min(1.0, 1.25 - load)) * spd_f
    rate_now = target * factor                   # veh/h, corridor-wide
    _peak_stats["rate_now"] = rate_now
    per_step = rate_now / 3600.0 * DELTA_TIME     # vehicles to add this action step
    qby = _junction_queues()
    for j in controller.junctions:
        if not j.get("inject_routes"):
            continue
        q = qby.get(j["idx"], 0)
        if q >= 24:                              # already backed up — leave it alone
            continue
        local = 1.0 if q < 12 else 0.35          # ease off as it fills
        exp = per_step * _PEAK_WEIGHTS.get(j["idx"], 0.0) * local
        n = int(exp) + (1 if np.random.random() < (exp % 1.0) else 0)
        if n:
            _spawn_on_junction(j, n, vtypes, route_cache)


def _clear_junction(controller: QueueActuatedController, tid: str,
                    min_acc_wait: float = 90.0, cap: int = 25) -> int:
    """Break a chronically-stuck junction: remove the vehicles on its approach
    lanes that have racked up the most waiting time (head of the jam), so the
    green can actually discharge the rest."""
    ids: set = set()
    for lane in controller._lanes_by_tls.get(tid, []):
        try:
            ids.update(traci.lane.getLastStepVehicleIDs(lane))
        except traci.TraCIException:
            pass
    n = 0
    for vid in ids:
        if n >= cap:
            break
        try:
            if traci.vehicle.getAccumulatedWaitingTime(vid) < min_acc_wait:
                continue
            road = traci.vehicle.getRoadID(vid)
            if not road or road.startswith(":"):
                continue
            traci.vehicle.remove(vid)
            n += 1
        except traci.TraCIException:
            pass
        _forget_vehicle(vid)
    try:
        traci.simulation.clearPending()
    except traci.TraCIException:
        pass
    return n


def _auto_unclog(controller: QueueActuatedController, step: int,
                 total_halted: int, total_wait: float) -> bool:
    """Safety net that actually catches a single chronically-jammed junction
    (the real failure mode — Thapathali sitting at a 40-car queue for hours):
    if any junction's queue stays in the 'stuck' band for > ~2.5 min, surgically
    clear the head of its jam.  Plus a corridor-wide backstop."""
    acted = False
    qby = _junction_queues()
    for j in controller.junctions:
        idx, tid, q = j["idx"], j["tls_id"], qby.get(j["idx"], 0)
        if q >= _BIGQ_ON:
            _bigq_since.setdefault(idx, step)
        elif q < _BIGQ_OFF:
            _bigq_since.pop(idx, None)
        since = _bigq_since.get(idx)
        if (since is not None and step - since >= _STUCK_STEPS
                and step - _last_autoclear.get(idx, -9999) >= 24):
            _last_autoclear[idx] = step
            _bigq_since[idx] = step
            n = _clear_junction(controller, tid)
            _peak_stats["recoveries"] += 1
            print(f"  [auto-unclog] step {step}: {j['name']} queue stuck "
                  f"~{(step - since) * DELTA_TIME}s (q={q}) — cleared {n}", flush=True)
            acted = True
    if ((total_halted > 200 or total_wait > 5000)
            and step - _last_autoclear.get("ALL", -9999) >= 30):
        _last_autoclear["ALL"] = step
        n = _clear_jam(wait=150.0)
        _peak_stats["recoveries"] += 1
        print(f"  [auto-unclog] step {step}: corridor-wide — cleared {n} "
              f"(halted={total_halted}, wait={total_wait:.0f})", flush=True)
        acted = True
    return acted


def _forget_vehicle(vid: str):
    """Drop a vehicle from every tracking set and cancel its TraCI subscription
    so SUMO doesn't spend the next few steps logging 'Vehicle X is not known'."""
    _injected_alive.discard(vid)
    _inject_pending_since.pop(vid, None)
    if vid in _subscribed_vehs:           # only unsubscribe what we actually subscribed
        _subscribed_vehs.discard(vid)
        try:
            traci.vehicle.unsubscribe(vid)
        except traci.TraCIException:
            pass


def _stuck_on_edge(vid: str, thresh: float) -> bool:
    """True if ``vid`` has been standing still for ``thresh`` seconds AND is
    sitting on a normal edge — i.e. safely removable.  Excludes vehicles that
    are teleporting or mid-junction, where ``traci.vehicle.remove`` just errors.
    """
    try:
        if traci.vehicle.getWaitingTime(vid) < thresh:
            return False
        road = traci.vehicle.getRoadID(vid)
        return bool(road) and not road.startswith(":")
    except traci.TraCIException:
        return False


def _clear_jam(wait: float = CLEARJAM_WAIT) -> int:
    """Unclog the corridor: drop every pending insertion and remove every
    vehicle that has been standing still for ``wait`` seconds.  The UI's
    "Clear jam" button uses the default (90 s, aggressive); the automatic
    safety net passes a longer threshold so it only touches real gridlock."""
    try:
        traci.simulation.clearPending()
    except traci.TraCIException:
        pass
    for vid in list(_inject_pending_since):
        _forget_vehicle(vid)
    n = 0
    for vid in traci.vehicle.getIDList():
        if _stuck_on_edge(vid, wait):
            try:
                traci.vehicle.remove(vid)
                n += 1
            except traci.TraCIException:
                pass
            _forget_vehicle(vid)
    print(f"  [clear] unclogged — removed {n} standing vehicles + all pending",
          flush=True)
    return n


def _refresh_injected_sets():
    """Recompute the injected-vehicle bookkeeping straight from SUMO (called once
    per action step, before injecting).  Derived from the ``inj`` id prefix so it
    stays correct no matter how a vehicle entered or left — the old approach of
    intersecting a hand-maintained set with ``getIDList()`` silently dropped
    vehicles that were still a step or two away from squeezing into a queue, so
    ``stats.injected`` read 0 even with injected traffic clearly on the road.
    """
    _injected_alive.clear()
    _injected_alive.update(v for v in traci.vehicle.getIDList() if v.startswith("inj"))
    try:
        _injected_stats["pending"] = sum(
            1 for v in traci.simulation.getPendingVehicles() if v.startswith("inj"))
    except traci.TraCIException:
        _injected_stats["pending"] = 0


def _manage_injected():
    """Remove injected vehicles that have been frozen solid on an edge for
    > ``INJ_FROZEN_WAIT`` so a jam doesn't silt the corridor up permanently."""
    removed = 0
    for vid in list(_injected_alive):
        if removed >= 40:
            break
        if _stuck_on_edge(vid, INJ_FROZEN_WAIT):
            try:
                traci.vehicle.remove(vid)
                removed += 1
            except traci.TraCIException:
                pass
            _forget_vehicle(vid)


def _drain_bursts(controller: QueueActuatedController, vtypes: list,
                  route_cache: dict):
    """Process every queued 'add N vehicles now' / 'clear jam' request (called on
    the sim thread at the top of each action step)."""
    with _burst_lock:
        pending = _burst_queue[:]
        _burst_queue.clear()
    if not pending:
        return

    with _data_lock:
        active_stalls = set(sim_data.get("active_stalls", {}))
    for tls_id, count in pending:
        if tls_id == "CLEAR":
            n = _clear_jam()
            _note_burst(f"Cleared {n} stuck vehicle(s) + pending insertions")
            continue
        if tls_id == "ALL":
            with_routes = [j for j in controller.junctions if j.get("inject_routes")]
            # prefer entries that are not already gridlocked
            js = [j for j in with_routes if str(j["idx"]) not in active_stalls] or with_routes
            if not js:
                _note_burst("Platoon: no usable corridor entry")
                continue
            per = max(1, count // len(js))
            total = sum(_spawn_on_junction(j, per, vtypes, route_cache)
                        for j in js)
            tail = "" if total >= min(count, per * len(js)) else " — the rest couldn't find room"
            _note_burst(f"Platoon: {total} of {count} vehicles entered "
                        f"across {len(js)} entries{tail}")
        else:
            try:
                j = controller.by_idx.get(int(tls_id))
            except ValueError:
                continue
            if not j:
                continue
            total = _spawn_on_junction(j, count, vtypes, route_cache)
            tail = "" if total >= count else " — the rest couldn't find room (entry full)"
            _note_burst(f"{j['name']}: {total} of {count} vehicles entered{tail}")


# ── Main ────────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser(
        description="Kathmandu adaptive-signal corridor — live web demo",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--steps", type=int, default=10800,
                    help="Action steps (default 10800 ~ 15 h simulated at 5 s/step). "
                         "When they run out the dashboard stays live on the final "
                         "frame instead of the server exiting.")
    ap.add_argument("--speed", type=float, default=None,
                    help="How many times faster than real time the simulation runs "
                         "(default 15, or 7 with --demo). Lower = slower / more "
                         "watchable. 0 = as fast as possible (finishes in seconds).")
    ap.add_argument("--demo", action="store_true",
                    help="Preset for a ~10-minute live walkthrough: watchable pace, "
                         "a busy corridor from the first few seconds, and a load the "
                         "corridor visibly works at. Equivalent to --speed 7 "
                         "--traffic-scale 0.22 --peak-vph 3200 plus a starting "
                         "platoon; anything you also pass overrides it.")
    ap.add_argument("--port", type=int, default=8888, help="Web server port")
    ap.add_argument("--traciport", type=int, default=None,
                    help="TraCI port (auto-selected if omitted)")
    ap.add_argument("--traffic-scale", type=float, default=None,
                    help="Scale on the base route-file demand (default 0.16, or 0.22 "
                         "with --demo). The base file front-loads ~9,600 vehicles in "
                         "10 min then goes silent — the sustained load is --peak-vph.")
    ap.add_argument("--peak-vph", type=int, default=None,
                    help="Sustained peak-hour demand fed through the corridor, "
                         "vehicles/hour (default 3200, incl. --demo — the rate "
                         "these signals clear smoothly). Self-throttles globally and "
                         "per-junction, and an auto-unclog frees any junction that "
                         "stays jammed. The real 9–11 am volume (~18k / 2 h ≈ 9000/h) "
                         "is well above corridor capacity — push the UI slider up to "
                         "watch it saturate. 0 = off (sliders/bursts only).")
    ap.add_argument("--teleport", type=int, default=90,
                    help="Seconds a vehicle may sit fully gridlocked before SUMO "
                         "teleports it past the jam (default 90). Keeps spillback from "
                         "the wider network from permanently freezing the corridor — "
                         "lower = clusters clear faster. -1 disables (a long run then "
                         "slowly locks solid).")
    ap.add_argument("--inject-mode", choices=["corridor", "junction"],
                    default="corridor",
                    help="How added vehicles (inflow sliders / bursts / peak demand) "
                         "are routed. 'corridor' (default): enter at a junction and "
                         "travel THROUGH several downstream junctions to a corridor "
                         "exit — a real journey. 'junction': just cross the one "
                         "junction (for stress-testing a single signal in isolation).")
    ap.add_argument("--signal-clearance", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="Bug 1 fix: hold one action-step of all-red before "
                         "switching between conflicting greens at a junction with "
                         "no dedicated yellow phase (New Baneshwor, Maitighar, the "
                         "Thapathali clusters). On by default; --no-signal-clearance "
                         "restores the old instant green->green switch.")
    ap.add_argument("--min-service", action="store_true",
                    help="Bug 2 fix: force-serve any stage that has gone unserved "
                         "for longer than --starve-s while it still has a queue, so "
                         "a movement that never reaches the CALL_THRESH demand can't "
                         "starve indefinitely. Off by default.")
    ap.add_argument("--starve-s", type=float, default=90.0,
                    help="Seconds a stage may go unserved before --min-service "
                         "forces it (default 90).")
    ap.add_argument("--smart-recovery", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="Bug 7 fix: during stall recovery, round-robin only "
                         "through stages that actually have a queue (worst first) "
                         "instead of every stage — the blind cycle holds the "
                         "jammed approach red while empty cross phases get 16-28 s "
                         "of green. On by default; --no-smart-recovery restores "
                         "the old blind round-robin.")
    ap.add_argument("--corridor-align", action=argparse.BooleanOptionalAction,
                    default=True,
                    help="Bug 8 fix: derive each junction's corridor phase from "
                         "the geometry (bearing toward its corridor neighbours) "
                         "instead of corridor.json's east-west assumption, which "
                         "is wrong on the north-south Maitighar->Tripureshwor leg "
                         "and made the controller prioritise an empty phase. On "
                         "by default; --no-corridor-align uses the JSON value.")
    args = ap.parse_args()

    # resolve the pace/demand knobs — --demo bumps the ones you didn't set yourself
    args.speed = args.speed if args.speed is not None else (7.0 if args.demo else 15.0)
    args.traffic_scale = (args.traffic_scale if args.traffic_scale is not None
                          else (0.22 if args.demo else 0.16))
    args.peak_vph = (args.peak_vph if args.peak_vph is not None
                     else (1600 if args.demo else 3200))

    junctions = load_corridor_junctions()
    if not junctions:
        print("FATAL: data/corridor.json not found — run scripts/build_corridor.py first")
        return
    if args.demo:
        _burst_queue.append(("ALL", 60))      # start with a platoon so it's busy at 0:00
                                              # (was 140 — a big opening platoon spikes
                                              # the corridor for ~10 min before it warms up)
        print("""
━━━ DEMO MODE · suggested 10-minute walkthrough ━━━━━━━━━━━━━━━━━━━━
 0:00  The map & corridor — adaptive signals, Tinkune → Tripureshwor,
       vehicles coloured by speed. Roughly a minute of simulated time
       passes every ~8 s.
 1:00  CONTROL tab — walk one junction card: live signal + countdown,
       which approach is being served, queue / passed / rate.
 2:30  Drag "Peak-hour demand" up toward 9,000 — queues build, the
       signals re-prioritise the longest approach, the corridor loads up.
 4:00  Tap "Adaptive control ON" to switch to FIXED-TIME — on the METRICS
       tab watch total waiting time climb.
 5:30  Tap again to RESUME ADAPTIVE — watch it recover.
 6:30  "Release 100", or "+50" on one junction card — watch that signal
       react within a cycle.
 7:30  Point out a "self-recovered from gridlock N×" note, or hit
       "Clear jam" to unclog instantly.
 8:30  METRICS tab — throughput, waiting-time & vehicles-on-road trends,
       fleet mix.
 9:30  ABOUT tab — how the queue-actuated controller decides.
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
""", flush=True)
    print(f"[corridor] {len(junctions)} signals: "
          + " -> ".join(j["name"] for j in junctions))

    # corridor-spanning injection: each junction's entry approaches and its valid
    # downstream destinations, straight from its inject_routes [approach, exit] pairs.
    _inject_mode["v"] = args.inject_mode
    for _j in junctions:
        _pairs = _j.get("inject_routes") or []
        _corr_entries[_j["idx"]] = sorted({p[0] for p in _pairs})
        _corr_exits[_j["idx"]] = sorted({p[1] for p in _pairs})
    print(f"[inject] mode={_inject_mode['v']} "
          + ("(added vehicles travel through several junctions)"
             if _inject_mode["v"] == "corridor" else "(added vehicles cross one junction)"))

    # peak-hour ambient demand: the two fragile junctions (New Baneshwor's fused
    # mega-signal, Thapathali's 10-phase) get a smaller share; the clean signals
    # take the rest, so the flow goes where it can actually discharge.
    _peak_vph["target"] = max(0, min(20000, args.peak_vph))
    _pw = {"tinkune": 0.30, "new baneshwor chowk": 0.11, "maitighar": 0.24,
           "thapathali": 0.11, "tripureshwor": 0.24}
    raw = {j["idx"]: _pw.get(j["name"].strip().lower(), 1.0 / len(junctions))
           for j in junctions if j.get("inject_routes")}
    tot = sum(raw.values()) or 1.0
    _PEAK_WEIGHTS.update({k: v / tot for k, v in raw.items()})
    if _peak_vph["target"]:
        print(f"[peak] sustained demand ~{_peak_vph['target']} veh/h "
              f"(≈ {_peak_vph['target'] * 2:,} over a 2-hour peak), self-throttling")

    print("Cleaning up stale SUMO processes...")
    _cleanup_stale_sumo()

    _use_corridor_net = DEMO_NET_FILE != NET_FILE
    print(f"Parsing road network ({'corridor net' if _use_corridor_net else '~30-90 s on first run'})...")
    import sumolib
    net = sumolib.net.readNet(DEMO_NET_FILE)
    global _net_ref
    _net_ref = net

    # bounds from corridor.json, with a little air around the outer junctions
    lons = [j["lon"] for j in junctions]
    lats = [j["lat"] for j in junctions]
    pad = 0.003
    bounds = {
        "min_lon": min(lons) - pad, "max_lon": max(lons) + pad,
        "min_lat": min(lats) - pad, "max_lat": max(lats) + pad,
    }

    roads = _build_roads_json(net, bounds)
    print(f"[roads] {len(roads)} segments inside the corridor box")

    import math as _math

    def _approach_points(edge_ids, cx, cy, setback=9.0, merge_deg=38.0):
        """One signal post per approach *direction*: raw approach edges are
        grouped by compass bearing (a fused mega-junction like New Baneshwor has
        ~15 approach edges but only ~4 real directions), and each group keeps one
        post at the lane closest to the junction centre."""
        raw = []
        seen = set()
        for eid in edge_ids:
            if eid in seen:
                continue
            seen.add(eid)
            try:
                shape = net.getEdge(eid).getShape()
            except Exception:
                continue
            if len(shape) < 2:
                continue
            (x1, y1), (x2, y2) = shape[-2], shape[-1]
            dx, dy = x2 - x1, y2 - y1
            d = _math.hypot(dx, dy) or 1.0
            px, py = x2 - dx / d * setback, y2 - dy / d * setback
            lon, lat = lonlat(px, py)
            raw.append({"edge": eid, "lon": lon, "lat": lat, "_x": px, "_y": py,
                        "bearing": _math.degrees(_math.atan2(dx, dy)) % 360.0})

        raw.sort(key=lambda a: a["bearing"])
        groups: list[list] = []
        for a in raw:
            for g in groups:
                gap = abs(a["bearing"] - g[0]["bearing"]) % 360.0
                if min(gap, 360.0 - gap) < merge_deg:
                    g.append(a)
                    break
            else:
                groups.append([a])
        if len(groups) > 1:
            gap = abs(groups[0][0]["bearing"] - groups[-1][0]["bearing"]) % 360.0
            if min(gap, 360.0 - gap) < merge_deg:
                groups[0].extend(groups.pop())

        out = []
        for g in groups:
            rep = min(g, key=lambda a: (a["_x"] - cx) ** 2 + (a["_y"] - cy) ** 2)
            out.append({"lon": rep["lon"], "lat": rep["lat"],
                        "bearing": rep["bearing"],
                        "edges": [a["edge"] for a in g]})
        return out

    def _fixed_approaches(points, geom):
        """Pin posts at exact user-supplied lon/lat points; each borrows the
        bearing + served-edge list of the nearest geometry-derived approach so
        the lamp state still tracks the signal."""
        clon = sum(p[0] for p in points) / len(points)
        clat = sum(p[1] for p in points) / len(points)
        coslat = _math.cos(_math.radians(clat))
        res = []
        for lon, lat in points:
            brg = _math.degrees(_math.atan2((lon - clon) * coslat,
                                            lat - clat)) % 360.0
            near = min(geom, key=lambda a: min(abs(a["bearing"] - brg) % 360.0,
                                               360.0 - abs(a["bearing"] - brg) % 360.0),
                       default=None) if geom else None
            res.append({"lon": lon, "lat": lat, "bearing": brg,
                        "edges": near["edges"] if near else []})
        return res

    # Per-direction signal posts are only wanted at New Baneshwor chowk; every
    # other junction keeps a single marker. The four posts there are pinned to
    # the exact points the user marked (DMS -> decimal).
    APPROACH_JUNCTIONS = {"new baneshwor chowk"}
    NB_FIXED_APPROACHES = [
        (85.335611, 27.688278),
        (85.335500, 27.688222),
        (85.335556, 27.688333),
        (85.335583, 27.688222),
    ]

    tls_points, active_places = {}, []
    for j in junctions:
        try:
            _jx, _jy = net.convertLonLat2XY(j["lon"], j["lat"])
        except Exception:
            _jx = _jy = 0.0
        # Bug 3: derive one signal post per approach direction for EVERY junction
        # (was New Baneshwor only), so /data.locations[k].approach_states carries
        # the served direction everywhere and the map can show which way each
        # junction is serving. New Baneshwor keeps its hand-pinned post positions.
        geom = _approach_points(j.get("approach_edges", []), _jx, _jy)
        approaches = (
            _fixed_approaches(NB_FIXED_APPROACHES, geom)
            if j["name"].strip().lower() in APPROACH_JUNCTIONS else geom
        )
        tls_points[j["tls_id"]] = {
            "id": j["idx"], "lon": j["lon"], "lat": j["lat"], "name": j["name"],
            "approaches": approaches,
        }
        active_places.append({"id": j["idx"], "name": j["name"],
                              "tls_id": j["tls_id"], "zone": "Kathmandu"})

    node_map = {n.getID(): n for n in net.getNodes()}
    landmarks = []
    for lm in KATHMANDU_LANDMARKS:
        node = node_map.get(lm["node"])
        if node is None:
            continue
        lon, lat = lonlat(*node.getCoord())
        if not (bounds["min_lon"] - 0.01 <= lon <= bounds["max_lon"] + 0.01
                and bounds["min_lat"] - 0.01 <= lat <= bounds["max_lat"] + 0.01):
            continue
        landmarks.append({"name": lm["name"], "zone": lm["zone"],
                          "lon": round(lon, 6), "lat": round(lat, 6)})

    centre = [(bounds["min_lon"] + bounds["max_lon"]) / 2,
              (bounds["min_lat"] + bounds["max_lat"]) / 2]
    with _data_lock:
        scene_data["roads"] = roads
        scene_data["tls_points"] = tls_points
        scene_data["places"] = active_places
        scene_data["landmarks"] = landmarks
        scene_data["corridor_bounds"] = bounds
        scene_data["map_centre"] = centre
        # tiny static keys kept in /data too, so the 3D view can place lights
        # and frame the camera before /scene finishes downloading
        sim_data["tls_points"] = tls_points
        sim_data["corridor_bounds"] = bounds
        sim_data["map_centre"] = centre
        sim_data["places"] = active_places

    server = HTTPServer(("0.0.0.0", args.port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://localhost:{args.port}"
    print(f"\n  Dashboard: {url}\n  3D view:   run `npm run dev` in frontend-3d/\n")

    traci_port = args.traciport or _find_free_port()
    print(f"Starting SUMO on TraCI port {traci_port}...")
    sumo_cmd = [
        "sumo",
        "--net-file", DEMO_NET_FILE,
        "--remote-port", str(traci_port),
        "--begin", "0",
        "--no-step-log", "--no-warnings", "true",
        "--time-to-teleport", str(args.teleport),
        # a vehicle that can't find a gap to enter within this many seconds is
        # skipped by SUMO itself — keeps burst/inflow spam from piling up
        # invisibly at a congested corridor entrance.
        "--max-depart-delay", "45",
        "--waiting-time-memory", "1000",
        "--seed", "42",
        "--end", str(args.steps * DELTA_TIME + 200),
    ]
    if _use_corridor_net:
        # small corridor net: no base route file — all traffic is injected
        # (opening platoon + --peak-vph ambient + UI sliders/bursts). Supply the
        # vType defs (no .rou.xml to carry them) via an additional-file.
        import tempfile
        _vt_path = os.path.join(tempfile.gettempdir(), f"demo_vtypes_{os.getpid()}.add.xml")
        with open(_vt_path, "w", encoding="utf-8") as _f:
            _f.write(_DEMO_VTYPE_XML)
        sumo_cmd += ["--additional-files", _vt_path]
        print("  [net] corridor-only net — injection-only (no base route file)")
    else:
        sumo_cmd[1:1] = ["-c", CONFIG_FILE]        # pulls in kathmandu.rou.xml
        sumo_cmd += ["--scale", str(max(0.01, args.traffic_scale))]
    sumo_proc = subprocess.Popen(sumo_cmd)
    print(f"  demand scale {args.traffic_scale}  ·  teleport-after {args.teleport}s")
    for attempt in range(240):
        time.sleep(0.5)
        try:
            traci.init(traci_port)
            break
        except Exception:
            if attempt == 239:
                sumo_proc.kill()
                print("FAILED: SUMO did not open the TraCI port within 120 s")
                return
    print("SUMO connected.")

    traci.simulation.subscribe([
        _C.VAR_DEPARTED_VEHICLES_IDS,
        _C.VAR_ARRIVED_VEHICLES_IDS,
        _C.VAR_TELEPORT_STARTING_VEHICLES_IDS,
    ])

    controller = QueueActuatedController(junctions, clearance=args.signal_clearance,
                                         min_service=args.min_service,
                                         starve_s=args.starve_s,
                                         smart_recovery=args.smart_recovery,
                                         corridor_align=args.corridor_align)
    controller.subscribe()

    if _inject_mode["v"] == "corridor":
        _build_corridor_routes(junctions)     # one-time findRoute work

    vtypes = [t for t in traci.vehicletype.getIDList() if t in _DEMO_VTYPES] \
        or list(_DEMO_VTYPES)
    route_cache: dict = {}

    try:
        webbrowser.open(url)
    except Exception:
        pass

    cum_arrived = cum_departed = 0
    subscribed_vehs = _subscribed_vehs        # module-global (shared with cleanup helpers)
    subscribed_vehs.clear()
    _q_hist = {str(j["idx"]): [] for j in junctions}
    _w_hist = {str(j["idx"]): [] for j in junctions}
    _crossed = {str(j["idx"]): 0 for j in junctions}     # cumulative pass-throughs
    _on_appr = {str(j["idx"]): set() for j in junctions}  # veh ids on approach lanes
    _cross_hist = {str(j["idx"]): [] for j in junctions}  # per-step served, ~2 min
    _stall_state.clear()
    for j in junctions:
        _stall_state[str(j["idx"])] = {"active": False}
    prev_halted = 0
    prev_wait = 0.0
    prev_onroad = 0
    prev_speed_kmh = 30.0
    # keep the simulation at a watchable pace: one action step covers DELTA_TIME
    # simulated seconds, so at `speed`x real time it should take DELTA_TIME/speed
    # wall-clock seconds. Without this the whole run blasts past in ~90 s.
    real_dt = (DELTA_TIME / args.speed) if args.speed and args.speed > 0 else 0.0

    try:
        for step in range(args.steps):
            _t_step = time.time()
            _refresh_injected_sets()
            _drain_bursts(controller, vtypes, route_cache)
            _inject_traffic(controller, vtypes, route_cache)
            _ambient_inject(controller, vtypes, route_cache, prev_halted,
                            prev_onroad, prev_speed_kmh)
            _auto_unclog(controller, step, prev_halted, prev_wait)

            for _ in range(DELTA_TIME):
                traci.simulationStep()
                sim_res = traci.simulation.getSubscriptionResults() or {}
                for vid in sim_res.get(_C.VAR_DEPARTED_VEHICLES_IDS, []):
                    if vid not in subscribed_vehs:
                        traci.vehicle.subscribe(vid, _VEH_SUB_VARS)
                        subscribed_vehs.add(vid)
                for vid in sim_res.get(_C.VAR_ARRIVED_VEHICLES_IDS, []):
                    subscribed_vehs.discard(vid)   # SUMO drops the sub on arrival
                    _injected_alive.discard(vid)
                    _inject_pending_since.pop(vid, None)
                for vid in sim_res.get(_C.VAR_TELEPORT_STARTING_VEHICLES_IDS, []):
                    _forget_vehicle(vid)           # cancel the sub so it stops erroring

            controller.step()
            _manage_injected()

            sim_t = step * DELTA_TIME
            locations_data: dict = {}
            total_wait = 0.0
            total_halted = 0
            max_queue = 0

            for j in junctions:
                tid = j["tls_id"]
                if tid not in controller._lanes_by_tls:
                    continue
                key = str(j["idx"])
                lanes = controller._lanes_by_tls[tid]
                q_sum = w_sum = cnt_sum = 0
                spd_sum = spd_n = 0
                cur_ids: set = set()
                for lane in lanes:
                    r = traci.lane.getSubscriptionResults(lane) or {}
                    q = r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                    q_sum += q
                    w_sum += r.get(_C.VAR_WAITING_TIME, 0.0)
                    cnt_sum += r.get(_C.LAST_STEP_VEHICLE_NUMBER, 0)
                    cur_ids.update(r.get(_C.LAST_STEP_VEHICLE_ID_LIST, ()))
                    s = r.get(_C.LAST_STEP_MEAN_SPEED, -1.0)
                    if s >= 0:
                        spd_sum += s
                        spd_n += 1
                    max_queue = max(max_queue, q)
                avg_spd = spd_sum / spd_n if spd_n else 0.0
                total_wait += w_sum
                total_halted += q_sum

                # throughput: vehicles that were on this junction's approach
                # lanes last step and have now left them = vehicles it served.
                served_now = len(_on_appr[key] - cur_ids)
                _on_appr[key] = cur_ids
                _crossed[key] += served_now
                ch = _cross_hist[key]
                ch.append(served_now)
                if len(ch) > 24:
                    ch.pop(0)
                served_rate = (sum(ch) / (len(ch) * DELTA_TIME / 60.0)
                               if ch else 0.0)

                q_by_phase = controller._queue_by_phase(tid)
                sig = controller.signal_state(tid, q_by_phase)

                # per-approach lamp state (one entry per approach post)
                gedges = controller.green_approach_edges(tid)
                ymode = controller._mode.get(tid) == "yellow"
                appr_states = [
                    "yellow" if ymode
                    else ("green" if any(e in gedges for e in a["edges"]) else "red")
                    for a in tls_points[tid].get("approaches", [])
                ]

                with _inflow_lock:
                    rate = _inflow_rates.get(key, 0.0)

                locations_data[key] = {
                    "name": j["name"],
                    "queue": int(q_sum),
                    "wait": round(w_sum, 1),
                    "count": int(cnt_sum),
                    "crossed": _crossed[key],
                    "served_rate": round(served_rate, 1),
                    "speed": round(avg_spd, 2),
                    "phase": sig["served_phase"],
                    "is_green": sig["signal"] == "green",
                    "is_stall": False,
                    "inflow_rate": rate,
                    "tls_id": tid,
                    "approach_states": appr_states,
                    **sig,
                }

            # history append (before stall detection so q_hist[-1] == this step)
            for key, loc in locations_data.items():
                hq, hw = _q_hist[key], _w_hist[key]
                hq.append(loc["queue"])
                hw.append(loc["wait"])
                if len(hq) > 20:
                    hq.pop(0)
                if len(hw) > 20:
                    hw.pop(0)
                loc["q_hist"] = list(hq)
                loc["w_hist"] = list(hw)

            # stall detection + event log
            for j in junctions:
                key = str(j["idx"])
                if key not in locations_data:
                    continue
                loc = locations_data[key]
                q_now, w_now = loc["queue"], loc["wait"]
                hist = _q_hist[key]
                is_stall = False
                # A real gridlock: a LONG queue (not a normal signalised queue)
                # that isn't draining. The old q_now>0 / w_now>200 tripped on
                # every junction holding a routine ~10-car queue.
                if len(hist) >= 5 and q_now >= 15 and w_now > 300:
                    if hist[-5] > 0 and hist[-1] >= hist[-5] * 0.9:
                        is_stall = True
                loc["is_stall"] = is_stall
                if is_stall:
                    loc["switch_reason"] = f"gridlock — queue held {w_now / 60:.0f} min"

                stime = f"{sim_t // 60:02d}:{sim_t % 60:02d}"
                prev = _stall_state.get(key, {"active": False})
                if is_stall and not prev["active"]:
                    ev = {"junction": j["name"], "junction_idx": j["idx"],
                          "event": "stall_start", "sim_time": stime, "sim_step": step,
                          "wait_at_start": round(w_now, 1), "queue_at_start": int(q_now)}
                    with _stall_log_lock:
                        _stall_log.append(ev)
                    _stall_state[key] = {"active": True, "start_step": step}
                    print(f"  [STALL] {j['name']} START {stime} q={q_now} wait={w_now:.0f}s",
                          flush=True)
                elif not is_stall and prev.get("active"):
                    dur = step - prev.get("start_step", step)
                    ev = {"junction": j["name"], "junction_idx": j["idx"],
                          "event": "stall_end", "sim_time": stime, "sim_step": step,
                          "duration_s": dur * DELTA_TIME, "queue_at_end": int(q_now)}
                    with _stall_log_lock:
                        _stall_log.append(ev)
                    _stall_state[key] = {"active": False}
                    print(f"  [STALL] {j['name']} END   {stime} dur={dur * DELTA_TIME}s",
                          flush=True)

            # vehicles, clipped to the corridor box
            vdata: dict = {}
            total_speed = 0.0
            speed_n = 0
            bmnlon, bmxlon = bounds["min_lon"] - 0.002, bounds["max_lon"] + 0.002
            bmnlat, bmxlat = bounds["min_lat"] - 0.002, bounds["max_lat"] + 0.002
            _alive_now = set(traci.vehicle.getIDList())
            for vid in list(subscribed_vehs):
                if vid not in _alive_now:
                    _forget_vehicle(vid)   # gone (arrived / removed / skipped) — drop the sub
                    continue
                r = traci.vehicle.getSubscriptionResults(vid)
                if not r:
                    continue
                pos = r.get(_C.VAR_POSITION)
                if pos is None:
                    continue
                lon, lat = lonlat(pos[0], pos[1])
                if not (bmnlon <= lon <= bmxlon and bmnlat <= lat <= bmxlat):
                    continue
                speed = r.get(_C.VAR_SPEED, 0.0)
                vtype = r.get(_C.VAR_TYPE, "car")
                col = ("#ef4444" if speed < 1.0 else "#f59e0b" if speed < 5.0
                       else "#3b82f6" if speed < 10.0 else "#22c55e")
                # [lon, lat, speed-colour, radius, speed, angle, type]
                vdata[vid] = [lon, lat, col, VEH_RADIUS.get(vtype, 4),
                              round(speed, 1), round(r.get(_C.VAR_ANGLE, 0.0), 0),
                              vtype]
                total_speed += speed
                speed_n += 1

            cum_arrived += traci.simulation.getArrivedNumber()
            cum_departed += traci.simulation.getDepartedNumber()
            mean_speed = total_speed / speed_n if speed_n else 0.0
            last_reward = -total_wait / 1000.0

            lons_v = [v[0] for v in vdata.values()]
            lats_v = [v[1] for v in vdata.values()]
            if lons_v:
                mm = 0.001
                vdata["_bounds"] = [min(lons_v) - mm, max(lons_v) + mm,
                                    min(lats_v) - mm, max(lats_v) + mm]

            with _inflow_lock:
                inflow_snapshot = dict(_inflow_rates)

            with _data_lock:
                sim_data["vehicles"] = vdata
                sim_data["locations"] = locations_data
                sim_data["time"] = f"{sim_t // 60:02d}:{sim_t % 60:02d}"
                sim_data["step"] = step
                sim_data["inflow"] = inflow_snapshot
                sim_data["stats"] = {
                    "total_vehicles": len(vdata) - (1 if "_bounds" in vdata else 0),
                    "corridor_vehicles": sum(v.get("count", 0)
                                             for v in locations_data.values()),
                    "crossed_total": sum(_crossed.values()),
                    "halted": total_halted,
                    "speed": round(mean_speed, 2),
                    "wait": round(total_wait, 1),
                    "max_queue": max_queue,
                    "arrived": cum_arrived,
                    "departed": cum_departed,
                    "injected": len(_injected_alive),
                    "injected_pending": _injected_stats.get("pending", 0),
                    "burst_msg": _burst_msg["text"],
                    "burst_seq": _burst_msg["seq"],
                    "peak_vph": _peak_vph["target"],
                    "peak_rate_now": round(_peak_stats["rate_now"]),
                    "recoveries": _peak_stats["recoveries"],
                    "agent": "Queue-Actuated Adaptive Control",
                    "tls": len(junctions),
                    "last_reward": round(last_reward, 2),
                    "progress": round(step / args.steps * 100.0, 1),
                    "safety": controller.safety_state(
                        list(sim_data.get("disabled_tls", []))),
                }
                sim_data["stats"]["safety"]["auto_unclogs"] = _peak_stats["recoveries"]
                sim_data["stats"]["safety"]["stalled_junctions"] = sorted(
                    int(k) for k, v in _stall_state.items() if v.get("active"))
                with _stall_log_lock:
                    sim_data["stall_events"] = list(reversed(_stall_log[-20:]))
                sim_data["active_stalls"] = {k: v["active"]
                                             for k, v in _stall_state.items()
                                             if v.get("active")}
            prev_halted = total_halted
            prev_wait = total_wait
            prev_onroad = len(vdata) - (1 if "_bounds" in vdata else 0)
            prev_speed_kmh = mean_speed * 3.6

            if step % 60 == 0:
                print(f"  step {step:>4}/{args.steps} | {sim_t // 60:02d}:{sim_t % 60:02d}"
                      f" | V:{len(vdata)} inj:{len(_injected_alive)} H:{total_halted}"
                      f" | {mean_speed * 3.6:.0f} km/h wait:{total_wait:.0f}s"
                      f" R:{last_reward:.2f}", flush=True)

            if real_dt:
                lag = real_dt - (time.time() - _t_step)
                if lag > 0:
                    time.sleep(lag)

        # run finished — freeze on the final frame and keep the dashboard alive
        with _data_lock:
            sim_data.setdefault("stats", {})["finished"] = True
        print(f"\n✓ Simulation complete — {args.steps} steps "
              f"(~{args.steps * DELTA_TIME / 3600:.1f} h simulated). "
              f"Dashboard stays live on the final frame; press Ctrl+C to stop.",
              flush=True)
        while True:
            time.sleep(3600)

    except KeyboardInterrupt:
        print("\nStopped by user.")
    finally:
        try:
            traci.close()
        except Exception:
            pass
        try:
            sumo_proc.kill()
        except Exception:
            pass
        server.shutdown()
        print("Done.")


if __name__ == "__main__":
    main()
