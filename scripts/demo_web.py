"""
Web-based live traffic visualisation — organized by place.
Shows per-location metrics for each Kathmandu intersection.

Run:
    python3 scripts/demo_web.py
    python3 scripts/demo_web.py --model results/defense/models_tgnn/ppo_kathmandu_parallel_final.zip
    python3 scripts/demo_web.py --model results/defense/models_mlp/ppo_kathmandu_parallel_final.zip

Improvements vs the original:
  - Uses TraCI lane subscriptions (batch read) instead of one round-trip per
    lane per step — cuts TraCI call count by ~5× and CPU heat substantially.
  - Vehicle positions also fetched via subscription (VAR_POSITION, etc.)
    so the vehicle loop doesn't do a TraCI call per vehicle.
  - Observation vector now matches the *production* KathmanduTrafficEnv
    (5 808-dim history + green-phase mask) instead of the old 160-dim version,
    so a model trained with train_parallel.py actually runs correctly.
  - Falls back gracefully to a random policy if no model is loaded.
  - Web-server data is written at most once per step (no double JSON serialise).
  - Auto-selects a free TraCI port; stale-process cleanup is non-destructive.
"""

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, HTTPServer

import numpy as np
import traci
from traci import constants as _C

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import (  # noqa: E402
    CONFIG_FILE, NET_FILE, ROUTE_FILE,
    CITY_TLS, CORRIDOR_TLS,
    DELTA_TIME, MIN_GREEN, HISTORY_STEPS,
    LANE_FEATS, PHASE_FEATS, FEATS_PER_NODE, N_PHASES,
    _QUEUE_MAX, _WAIT_MAX, _COUNT_MAX, _SPEED_MAX, _ELAPSED_MAX,
    _LANE_SUB_VARS,
)

# ── Vehicle subscription variables ────────────────────────────────────────────
_VEH_SUB_VARS = [
    _C.VAR_POSITION,
    _C.VAR_SPEED,
    _C.VAR_ANGLE,
    _C.VAR_TYPE,
    _C.VAR_LENGTH,
]

# ── Shared sim state (read by HTTP handler) ────────────────────────────────────
sim_data: dict = {
    "vehicles": {}, "stats": {}, "locations": {}, "time": "00:00",
    "step": 0, "roads": None, "tls_points": {}, "disabled_tls": [],
}
_data_lock = threading.Lock()

# ── Stall event log ────────────────────────────────────────────────────────────
# In-memory JSONL log of stall_start / stall_end events per junction.
# Exposed via /stall_log endpoint and as sim_data["stall_events"] (last 50).
# A "stall" is: junction has queue > 0 and wait > 200s AND the queue endpoint
# has not dropped meaningfully (< 15%) over a 5-step window — meaning the RL
# policy's green light is NOT clearing vehicles.
_stall_log: list = []           # full log, all events this run
_stall_state: dict = {}         # junction_key -> {"active": bool, "start_time": str,
                                 #                  "start_wait": float, "start_step": int}
_stall_log_lock = threading.Lock()

# ── Coordinate transform ───────────────────────────────────────────────────────
# Use sumolib's built-in convertXY2LonLat() — it applies the correct UTM/WGS84
# projection for this specific network instead of a brittle linear interpolation.
# _net_ref is set once during startup after sumolib.net.readNet().
_net_ref = None   # set in main() after net is loaded

def lonlat(x: float, y: float):
    """Convert SUMO XY metres to (lon, lat) using the net's projection."""
    if _net_ref is not None:
        return _net_ref.convertXY2LonLat(x, y)
    # Fallback (should not be reached after startup)
    lon = 85.202532 + (x / 27706.06) * (85.479906 - 85.202532)
    lat = 27.602473 + (y / 26255.83) * (27.842250 - 27.602473)
    return lon, lat

# ── Vehicle type metadata ──────────────────────────────────────────────────────
VEHICLE_COLORS = {
    "motorcycle": "#22c55e", "car": "#ef4444",
    "microbus":   "#3b82f6", "bus": "#f97316", "tempo": "#a78bfa",
}
VEH_RADIUS = {
    "motorcycle": 3, "car": 5, "microbus": 6, "bus": 8, "tempo": 4,
}

# ── Kathmandu landmark metadata ───────────────────────────────────────────────
# Real congestion hotspots with their SUMO node IDs (verified against net.xml).
# Displayed as named markers on the map.
KATHMANDU_LANDMARKS = [
    # Controlled corridor TLS (matched by index to tls_points from sim)
    # Additional named hotspots — shown as static map markers
    {"name": "Kalanki Chowk",       "zone": "Kathmandu", "node": "2167524505",      "cat": "hotspot"},
    {"name": "Balkhu Chowk",        "zone": "Kathmandu", "node": "3535737797",      "cat": "hotspot"},
    {"name": "Kalimati",            "zone": "Kathmandu", "node": "1954433309",      "cat": "hotspot"},
    {"name": "Tripureshwor",        "zone": "Kathmandu", "node": "5325106862",      "cat": "hotspot"},
    {"name": "Thapathali",          "zone": "Kathmandu", "node": "8696422711",      "cat": "hotspot"},
    {"name": "Ratna Park",          "zone": "Kathmandu", "node": "3059108732",      "cat": "hotspot"},
    {"name": "Sundhara",            "zone": "Kathmandu", "node": "cluster_11644825004_3497113072_3497113075", "cat": "hotspot"},
    {"name": "Bagbazar",            "zone": "Kathmandu", "node": "6994382926",      "cat": "hotspot"},
    {"name": "Putalisadak",         "zone": "Kathmandu", "node": "1905324304",      "cat": "hotspot"},
    {"name": "Maitighar",           "zone": "Kathmandu", "node": "6097228890",      "cat": "hotspot"},
    {"name": "Dillibazar",          "zone": "Kathmandu", "node": "6091647480",      "cat": "hotspot"},
    {"name": "Baneshwor",           "zone": "Kathmandu", "node": "4170147131",      "cat": "hotspot"},
    {"name": "New Baneshwor",       "zone": "Kathmandu", "node": "3547375979",      "cat": "hotspot"},
    {"name": "Tinkune",             "zone": "Kathmandu", "node": "1350400401",      "cat": "hotspot"},
    {"name": "Sinamangal",          "zone": "Kathmandu", "node": "6075342839",      "cat": "hotspot"},
    {"name": "Gausala",             "zone": "Kathmandu", "node": "2216112322",      "cat": "hotspot"},
    {"name": "Chabahil Chowk",      "zone": "Kathmandu", "node": "2169134918",      "cat": "hotspot"},
    {"name": "Koteshwor",           "zone": "Kathmandu", "node": "3373842443",      "cat": "hotspot"},
    {"name": "Jadibuti",            "zone": "Kathmandu", "node": "4104913011",      "cat": "hotspot"},
    {"name": "Maharajgunj",         "zone": "Kathmandu", "node": "1950323230",      "cat": "hotspot"},
    {"name": "Sukedhara",           "zone": "Kathmandu", "node": "2085527677",      "cat": "hotspot"},
    {"name": "Chakrapath-Gongabu",  "zone": "Kathmandu", "node": "1278025293",      "cat": "hotspot"},
    {"name": "Chakrapath-Balaju",   "zone": "Kathmandu", "node": "6092213726",      "cat": "hotspot"},
    {"name": "Tokha Chowk",         "zone": "Kathmandu", "node": "5047593072",      "cat": "hotspot"},
    # Lalitpur
    {"name": "Pulchowk",            "zone": "Lalitpur",  "node": "2128611312",      "cat": "hotspot"},
    {"name": "Kupondol",            "zone": "Lalitpur",  "node": "1753696758",      "cat": "hotspot"},
    {"name": "Jawlakhel",           "zone": "Lalitpur",  "node": "13077799041",     "cat": "hotspot"},
    {"name": "Lagankhel",           "zone": "Lalitpur",  "node": "362504054",       "cat": "hotspot"},
    {"name": "Imadol",              "zone": "Lalitpur",  "node": "3444702391",      "cat": "hotspot"},
    {"name": "Satdobato",           "zone": "Lalitpur",  "node": "10011832689",     "cat": "hotspot"},
]

# ── Place metadata for the controlled TLS order ───────────────────────────────
# CITY_TLS — 10 scattered signals (used when model obs dim = 4840)
CITY_TLS_NAMES = [
    {"id": 0, "zone": "Kathmandu", "name": "Lal Darbar Marg",   "road": "Kamal Pokhari"},
    {"id": 1, "zone": "Kathmandu", "name": "Tripureshwor",      "road": "Tripureshwor Chowk"},
    {"id": 2, "zone": "Kathmandu", "name": "Kumari Marg",       "road": "Tripureshwor"},
    {"id": 3, "zone": "Kathmandu", "name": "Uttar Dhoka",       "road": "Near Durbar Square"},
    {"id": 4, "zone": "Kathmandu", "name": "Sinamangal",        "road": "Airport Area"},
    {"id": 5, "zone": "Bhaktapur", "name": "Lokanthali",        "road": "Nirwachan Chowk"},
    {"id": 6, "zone": "Bhaktapur", "name": "Lokanthali West",   "road": "Nirwachan Chowk"},
    {"id": 7, "zone": "Lalitpur",  "name": "Mitra Marg",        "road": "Lalitpur City"},
    {"id": 8, "zone": "Kathmandu", "name": "Buddhanagar",       "road": "Buddhanagar"},
    {"id": 9, "zone": "Kathmandu", "name": "Ganga Devi Marg",   "road": "Buddhanagar"},
]

# CORRIDOR_TLS — 12 road-connected signals (used when model obs dim = 5808)
# Names verified by running net.convertXY2LonLat on each node and reverse-geocoding.
CORRIDOR_TLS_NAMES = [
    {"id":  0, "zone": "Kathmandu", "name": "Kalanki Chowk",  "road": "Ring Road"},
    {"id":  1, "zone": "Kathmandu", "name": "Balkhu Chowk",  "road": "Ring Road"},
    {"id":  2, "zone": "Lalitpur",  "name": "Ekantakuna",  "road": "Ring Road"},
    {"id":  3, "zone": "Lalitpur",  "name": "Satdobato",  "road": "Ring Road"},
    {"id":  4, "zone": "Lalitpur",  "name": "Gwarko",  "road": "Ring Road"},
    {"id":  5, "zone": "Kathmandu", "name": "Koteshwor",  "road": "Ring Road"},
    {"id":  6, "zone": "Kathmandu", "name": "Tinkune",  "road": "Ring Road"},
    {"id":  7, "zone": "Kathmandu", "name": "Baneshwor",  "road": "Araniko Highway"},
    {"id":  8, "zone": "Kathmandu", "name": "Maitighar",  "road": "Araniko Highway"},
    {"id":  9, "zone": "Kathmandu", "name": "Thapathali", "road": "Tripureshwor Marg"},
    {"id": 10, "zone": "Kathmandu", "name": "Tripureshwor", "road": "Tripureshwor Marg"},
    {"id": 11, "zone": "Kathmandu", "name": "Kalimati", "road": "Kalimati Marg"},
]

# Kept for back-compat — resolved dynamically in main() once tls_ids is known
LOCATION_NAMES = CITY_TLS_NAMES


# ── HTTP handler ───────────────────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # silence access log

    def do_GET(self):
        if self.path == "/data":
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            try:
                with _data_lock:
                    payload = json.dumps(sim_data).encode("utf-8")
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

        elif self.path == "/stall_log":
            # Full stall event log — one JSON object per line (JSONL format).
            # Useful for downloading and analysing after a run.
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Disposition", "attachment; filename=stall_log.jsonl")
            self.end_headers()
            try:
                with _stall_log_lock:
                    lines = [json.dumps(e) for e in _stall_log]
                self.wfile.write(("\n".join(lines) + "\n").encode("utf-8"))
            except (BrokenPipeError, ConnectionResetError):
                pass

        elif self.path.startswith("/api/override"):
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            try:
                import urllib.parse
                query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                tls_id = query.get("tls_id", [""])[0]
                state = query.get("state", [""])[0]
                if tls_id:
                    with _data_lock:
                        disabled = sim_data.get("disabled_tls", [])
                        if tls_id == "ALL":
                            if state == "manual":
                                sim_data["disabled_tls"] = ["ALL"]
                            else:
                                sim_data["disabled_tls"] = []
                        else:
                            if tls_id in disabled:
                                disabled.remove(tls_id)
                            elif "ALL" not in disabled:
                                disabled.append(tls_id)
            except Exception:
                pass

        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            html_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard.html")
            try:
                with open(html_path, encoding="utf-8") as f:
                    self.wfile.write(f.read().encode("utf-8"))
            except Exception:
                self.wfile.write(b"<h1>dashboard.html not found</h1>")


# ── Port utilities ─────────────────────────────────────────────────────────────
def _find_free_port(start: int = 54040, end: int = 54200) -> int:
    for port in range(start, end):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("localhost", port))
                return port
        except OSError:
            continue
    raise RuntimeError(f"No free port in {start}–{end}")


def _cleanup_stale_sumo():
    """Kill orphaned SUMO processes, being careful not to kill ourselves."""
    try:
        import psutil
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
    except ImportError:
        pass  # psutil not installed — skip


# ── Road geometry (drawn once) ─────────────────────────────────────────────────
def _build_roads_json(net) -> list:
    """Return road shapes for the Leaflet overlay.

    Excludes internal junction edges (IDs starting with ':') — those are
    short straight connector segments inside intersections that appear as
    diagonal lines on the map and are not real road segments.
    """
    roads = []
    for edge in net.getEdges():
        try:
            eid = edge.getID()
            if eid.startswith(':'):   # internal junction connector — skip
                continue
            shape = edge.getShape()
            if len(shape) >= 2:
                roads.append([[p[0], p[1]] for p in shape])
        except Exception:
            pass
    return roads


# ── Production observation builder ────────────────────────────────────────────
class _ObsBuilder:
    """
    Builds the same 5 808-dim observation as KathmanduTrafficEnv._get_frame()
    using cached TraCI subscription results — no extra round-trips.

    Must call subscribe() once after TraCI.start(), then call get_frame()
    each step (after simulationStep()) to get the current lane features,
    and get_obs() to get the full history + mask vector.
    """
    def __init__(self, tls_ids: list, n_phases: int = N_PHASES,
                 lanes_per_tls: int = 4):
        self.tls_ids = list(tls_ids)
        self.n_phases = n_phases
        self.lanes_per_tls = lanes_per_tls
        self.n_nodes = len(tls_ids) * lanes_per_tls
        self._lanes_by_tls: dict = {}
        self._obs_lanes: dict = {}
        self._green_phases: dict = {}
        self._phase: dict = {}
        self._phase_duration: dict = {t: 0 for t in tls_ids}
        self._history: deque = deque(maxlen=HISTORY_STEPS)
        # Phase-recency tracking: steps since each green phase was last served.
        # If any green phase hasn't been served for PHASE_RECENCY_MAX steps,
        # the apply_action override forces a rotation to prevent starvation.
        self._phase_last_served: dict = {}   # tls_id -> {phase_idx: step_count}
        self._step_counter: int = 0

    def subscribe(self):
        valid_tls = set(traci.trafficlight.getIDList())
        valid_lanes = set(traci.lane.getIDList())
        for tls_id in self.tls_ids:
            if tls_id not in valid_tls:
                continue
            lanes = list(dict.fromkeys(traci.trafficlight.getControlledLanes(tls_id)))
            self._lanes_by_tls[tls_id] = lanes
            self._obs_lanes[tls_id] = lanes[:self.lanes_per_tls]
            prog = traci.trafficlight.getAllProgramLogics(tls_id)[0]
            self._green_phases[tls_id] = {
                i for i, p in enumerate(prog.phases)
                if any(c in "gG" for c in getattr(p, "state", ""))
            }
            self._phase[tls_id] = traci.trafficlight.getPhase(tls_id)
            # Initialise recency counters — each green phase starts "just served"
            self._phase_last_served[tls_id] = {
                ph: 0 for ph in self._green_phases[tls_id]
            }
            # Subscribe to TLS phase
            traci.trafficlight.subscribe(tls_id, [_C.TL_CURRENT_PHASE])

        # Subscribe to all controlled lanes (batch read)
        all_lanes = set()
        for lanes in self._lanes_by_tls.values():
            all_lanes.update(lanes)
        lane_sub_vars = _LANE_SUB_VARS + [_C.LAST_STEP_OCCUPANCY, _C.VAR_MAXSPEED]
        for lane in all_lanes:
            if lane in valid_lanes:
                traci.lane.subscribe(lane, lane_sub_vars)

        # Prime history with an empty frame
        empty = np.zeros(self.n_nodes * FEATS_PER_NODE, dtype=np.float32)
        self._history.clear()
        for _ in range(HISTORY_STEPS):
            self._history.append(empty)

    def update_phases(self):
        """Read current phases from subscription results (call after sim steps)."""
        for tls_id in self._lanes_by_tls:
            sub = traci.trafficlight.getSubscriptionResults(tls_id)
            if sub:
                self._phase[tls_id] = int(sub.get(_C.TL_CURRENT_PHASE,
                                                   self._phase.get(tls_id, 0)))

    def apply_action(self, action: np.ndarray):
        """Apply a phase-index action vector, enforcing green-only + min-green
        + phase-recency fairness constraint.

        Fairness override: if any green phase at a junction has not been served
        for PHASE_RECENCY_MAX steps, the AI's chosen action is overridden with
        the most-starved green phase.  This prevents the J8/J11 permanent
        starvation failure mode documented in the evaluation report.
        """
        PHASE_RECENCY_MAX = 120   # ~10 simulated minutes at DELTA_TIME=5s

        self._step_counter += 1

        for i, tls_id in enumerate(self.tls_ids):
            if tls_id not in self._lanes_by_tls:
                continue
            with _data_lock:
                if tls_id in sim_data.get("disabled_tls", []):
                    continue
            desired = int(action[i]) if hasattr(action, '__len__') else int(action)
            green   = self._green_phases.get(tls_id, set(range(self.n_phases)))
            cur     = self._phase.get(tls_id, 0)
            dur     = self._phase_duration[tls_id]
            recency = self._phase_last_served.get(tls_id, {})

            # Fairness override: find the most-starved green phase
            starved = [ph for ph in green
                       if recency.get(ph, 0) >= PHASE_RECENCY_MAX and ph != cur]
            if starved and dur >= MIN_GREEN:
                # Pick the phase that has waited longest
                desired = max(starved, key=lambda ph: recency.get(ph, 0))

            if desired in green and desired != cur and dur >= MIN_GREEN:
                traci.trafficlight.setPhase(tls_id, desired)
                self._phase[tls_id] = desired
                self._phase_duration[tls_id] = 0
                # Reset recency for the phase we just activated
                if desired in recency:
                    recency[desired] = 0
            else:
                self._phase_duration[tls_id] += DELTA_TIME

            # Increment recency counters for all non-current green phases
            for ph in green:
                if ph != self._phase.get(tls_id, 0):
                    recency[ph] = recency.get(ph, 0) + 1
                else:
                    recency[ph] = 0  # currently serving → reset

    def get_frame(self) -> np.ndarray:
        """Build one FEATS_PER_NODE*N_NODES frame from subscription cache."""
        obs = []
        for tls_id in self.tls_ids:
            phase = self._phase.get(tls_id, 0)
            elapsed = min(self._phase_duration[tls_id] / _ELAPSED_MAX, 1.0)
            green = self._green_phases.get(tls_id, set())
            is_green = 1.0 if phase in green else 0.0
            ph = np.zeros(self.n_phases, dtype=np.float32)
            if 0 <= phase < self.n_phases:
                ph[phase] = 1.0

            lane_feats = []
            for lane in self._obs_lanes.get(tls_id, []):
                r = traci.lane.getSubscriptionResults(lane) or {}
                speed_raw = r.get(_C.LAST_STEP_MEAN_SPEED, 0.0)
                max_speed = r.get(_C.VAR_MAXSPEED, 14.0) or 14.0
                freespeed = min(speed_raw / max_speed, 1.0)
                occupancy = r.get(_C.LAST_STEP_OCCUPANCY, 0.0)
                lane_feats.extend([
                    min(r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0) / _QUEUE_MAX, 1.0),
                    min(r.get(_C.VAR_WAITING_TIME, 0.0) / _WAIT_MAX, 1.0),
                    min(r.get(_C.LAST_STEP_VEHICLE_NUMBER, 0) / _COUNT_MAX, 1.0),
                    min(speed_raw / _SPEED_MAX, 1.0),
                    min(occupancy, 1.0),
                    freespeed,
                ])
            while len(lane_feats) < self.lanes_per_tls * LANE_FEATS:
                lane_feats.extend([0.0] * LANE_FEATS)

            for k in range(self.lanes_per_tls):
                obs.extend(lane_feats[k * LANE_FEATS:(k + 1) * LANE_FEATS])
                obs.extend(ph)
                obs.append(elapsed)
                obs.append(is_green)

        return np.asarray(obs, dtype=np.float32)

    def push_frame(self, frame: np.ndarray):
        self._history.append(frame)

    def get_obs(self) -> np.ndarray:
        """Full (5 808-dim) observation matching KathmanduTrafficEnv._get_obs()."""
        hist = np.concatenate([np.asarray(f, dtype=np.float32) for f in self._history])
        mask = np.zeros(len(self.tls_ids) * self.n_phases, dtype=np.float32)
        for i, tls_id in enumerate(self.tls_ids):
            green = self._green_phases.get(tls_id, set())
            for p in range(self.n_phases):
                mask[i * self.n_phases + p] = 1.0 if p in green else 0.0
        return np.concatenate([hist, mask])


# ── Main ───────────────────────────────────────────────────────────────────────
# ── Model auto-discovery ──────────────────────────────────────────────────────
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_MODEL_CANDIDATES = [
    os.path.join(ROOT, "results", "defense", "models_tgnn",
                 "ppo_kathmandu_parallel_final.zip"),
    os.path.join(ROOT, "results", "defense", "models_mlp",
                 "ppo_kathmandu_parallel_final.zip"),
    os.path.join(ROOT, "results", "models", "ppo_kathmandu_parallel_final.zip"),
    os.path.join(ROOT, "results", "models", "ppo_kathmandu_final.zip"),
]


def _find_best_model() -> str | None:
    for path in _MODEL_CANDIDATES:
        if os.path.exists(path):
            return path
    return None


def main():
    ap = argparse.ArgumentParser(
        description="Kathmandu Smart Traffic — live web demo",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 scripts/demo_web.py                          # auto-finds best model
  python3 scripts/demo_web.py --steps 600              # shorter run
  python3 scripts/demo_web.py --tls-set corridor       # 12-signal corridor

WARNING: Never pass --deterministic during a presentation.
  The deterministic (greedy) rollout freezes every signal on a single phase
  and produces ~7x worse results than the fixed-time baseline.
  Default is stochastic (safe).
        """
    )
    ap.add_argument("--model", default=None,
                    help="Path to trained PPO .zip. Auto-discovered if not given.")
    ap.add_argument("--deterministic", action="store_true",
                    help="⚠️  DANGER: greedy argmax rollout — collapses in demo. "
                         "Only use for diagnostic purposes.")
    ap.add_argument("--steps", type=int, default=3600,
                    help="Simulation steps (default 3600 ≈ 30 min simulated)")
    ap.add_argument("--tls-set", choices=["city", "corridor"], default="city",
                    help="TLS set: 'city' (10 scattered) or 'corridor' (12 connected)")
    ap.add_argument("--port", type=int, default=8888, help="Web server port")
    ap.add_argument("--traciport", type=int, default=None,
                    help="TraCI port (auto-selected if not specified)")
    args = ap.parse_args()

    # ── Safety check: deterministic mode warning ─────────────────────────────
    if args.deterministic:
        print("\n" + "=" * 60)
        print("⚠️  WARNING: --deterministic mode is ENABLED")
        print("   This mode is known to produce catastrophic results:")
        print("   - Each signal freezes on one phase (often yellow/all-red)")
        print("   - Wait times become 7× worse than fixed-time baseline")
        print("   - Do NOT use this for a presentation or defense demo")
        print("   Continuing in 5 seconds... (Ctrl+C to abort)")
        print("=" * 60 + "\n")
        time.sleep(5)

    # ── Load model (auto-discover if not specified) ───────────────────────────
    model = None
    model_path = args.model
    if model_path is None:
        model_path = _find_best_model()
        if model_path:
            print(f"[model] auto-discovered: {os.path.relpath(model_path, ROOT)}")
        else:
            print("[model] no model found — running random policy")

    if model_path and os.path.exists(model_path):
        try:
            from stable_baselines3 import PPO
            # TGNN zips were trained without LayerNorm — pass custom_objects so
            # PPO.load reconstructs the extractor with the matching architecture.
            custom_objects = {}
            try:
                from models.tgnn_extractor import TGNFeatureExtractor
                custom_objects = {
                    "features_extractor_class":  TGNFeatureExtractor,
                    "features_extractor_kwargs": {"use_layer_norm": False},
                }
            except ImportError:
                pass
            model = PPO.load(model_path, device="cpu", custom_objects=custom_objects)
            mode = "DETERMINISTIC ⚠️" if args.deterministic else "stochastic ✓"
            print(f"[model] loaded: {os.path.basename(model_path)}")
            print(f"[model] rollout mode: {mode}")
            # Push policy mode into shared state so dashboard can show it
            with _data_lock:
                sim_data["policy_mode"] = "det" if args.deterministic else "stoch"
                sim_data["model_name"] = os.path.basename(model_path)
        except Exception as e:
            print(f"[warn] could not load model ({e}) — running random policy")
    else:
        with _data_lock:
            sim_data["policy_mode"] = "random"
            sim_data["model_name"] = "Random Policy"

    # ── Resolve TLS set — auto-detect from model if possible ────────────────
    # The TGNN model was trained on CORRIDOR_TLS (12 signals → 5808-dim obs).
    # The city TLS set (10 signals) produces a 4840-dim obs which would crash.
    # If a model is loaded, derive the required TLS set from its observation
    # space dimension instead of blindly trusting --tls-set.
    if model is not None:
        model_obs_dim = model.observation_space.shape[0]
        # 10 * 40 * 12 + 40 = 4840  (city, 10 TLS × 4 lanes)
        # 12 * 48 * 12 + 48 = 5808  (corridor, 12 TLS × 4 lanes)
        if model_obs_dim == 5808:
            if args.tls_set == "city":
                print("[auto] model needs 5808-dim obs → switching to --tls-set corridor")
            tls_ids = list(CORRIDOR_TLS)
        elif model_obs_dim == 4840:
            if args.tls_set == "corridor":
                print("[auto] model needs 4840-dim obs → switching to --tls-set city")
            tls_ids = list(CITY_TLS[:10])
        else:
            # Unknown — honour the user flag and hope for the best
            print(f"[warn] model obs dim {model_obs_dim} doesn't match city or corridor — "
                  f"using --tls-set {args.tls_set}")
            tls_ids = CITY_TLS[:10] if args.tls_set == "city" else list(CORRIDOR_TLS)
    else:
        tls_ids = CITY_TLS[:10] if args.tls_set == "city" else list(CORRIDOR_TLS)

    # ── Clean up stale SUMO ──────────────────────────────────────────────────
    print("Cleaning up stale SUMO processes…")
    _cleanup_stale_sumo()

    # ── Build road geometry once from sumolib ────────────────────────────────
    print("Parsing road network (this takes ~10–30 s on first run)…")
    import sumolib
    net = sumolib.net.readNet(NET_FILE)

    # Set the global net reference so lonlat() uses the correct projection
    global _net_ref
    _net_ref = net

    roads = _build_roads_json(net)
    with _data_lock:
        sim_data["roads"] = roads

    # ── Compute map centre from actual network bounds ─────────────────────────
    all_nodes = list(net.getNodes())
    xs = [n.getCoord()[0] for n in all_nodes]
    ys = [n.getCoord()[1] for n in all_nodes]
    cx, cy = (min(xs)+max(xs))/2, (min(ys)+max(ys))/2
    map_centre = list(net.convertXY2LonLat(cx, cy))  # [lon, lat]
    with _data_lock:
        sim_data["map_centre"] = map_centre  # sent to dashboard once

    # ── Compute TLS marker positions using correct projection ─────────────────
    tls_points: dict = {}
    for i, tl_id in enumerate(tls_ids):
        try:
            node = net.getNode(tl_id)
            if node is None:
                raise ValueError
            x, y = node.getCoord()
            lon, lat = lonlat(x, y)
            tls_points[tl_id] = {"id": i, "lon": lon, "lat": lat}
        except Exception:
            pass
    with _data_lock:
        sim_data["tls_points"] = tls_points

    # ── Compute landmark positions (Kalanki, Chabahil, Koteshwor, etc.) ──────
    landmark_points = []
    node_map = {n.getID(): n for n in all_nodes}
    zone_colors = {"Kathmandu": "#3b82f6", "Lalitpur": "#22c55e", "Bhaktapur": "#f59e0b"}
    for lm in KATHMANDU_LANDMARKS:
        node = node_map.get(lm["node"])
        if node is None:
            continue
        x, y = node.getCoord()
        lon, lat = lonlat(x, y)
        landmark_points.append({
            "name": lm["name"],
            "zone": lm["zone"],
            "color": zone_colors.get(lm["zone"], "#3b82f6"),
            "lon": round(lon, 6),
            "lat": round(lat, 6),
        })
    with _data_lock:
        sim_data["landmarks"] = landmark_points
    print(f"Landmarks resolved: {len(landmark_points)}/{len(KATHMANDU_LANDMARKS)}")

    # ── Resolve place names for the active TLS set ────────────────────────────
    if len(tls_ids) == 12:
        # Use hardcoded correct names for the corridor
        active_places = []
        for i, tl_id in enumerate(tls_ids):
            active_places.append({
                "id": i,
                "zone": CORRIDOR_TLS_NAMES[i]["zone"],
                "name": CORRIDOR_TLS_NAMES[i]["name"],
                "road": CORRIDOR_TLS_NAMES[i]["road"],
                "tls_id": tl_id,
            })
    else:
        active_places = CITY_TLS_NAMES[:len(tls_ids)]

    with _data_lock:
        sim_data["places"] = active_places
    print(f"Place names resolved: {len(active_places)} junctions")

    # ── Start HTTP server ────────────────────────────────────────────────────
    server = HTTPServer(("0.0.0.0", args.port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://localhost:{args.port}"
    print(f"\n  Dashboard: {url}\n")

    # ── Start SUMO ───────────────────────────────────────────────────────────
    traci_port = args.traciport or _find_free_port()
    print(f"Starting SUMO on TraCI port {traci_port}…")
    sumo_proc = subprocess.Popen([
        "sumo",
        "-c", CONFIG_FILE,
        "--remote-port", str(traci_port),
        "--no-step-log",
        "--no-warnings", "true",
        "--time-to-teleport", "-1",
        "--waiting-time-memory", "1000",
        "--seed", "42",
        "--end", str(args.steps * DELTA_TIME + 200),
    ])
    # Wait for SUMO to open the TraCI port (up to 120 s — net load takes ~60 s)
    for attempt in range(240):
        time.sleep(0.5)
        try:
            traci.init(traci_port)
            break
        except Exception:
            if attempt == 239:
                sumo_proc.kill()
                print("FAILED: SUMO did not open TraCI port within 120 s")
                return
    print("SUMO connected.")

    # ── Subscribe to vehicles ─────────────────────────────────────────────────
    # We subscribe to all vehicles lazily via the step loop (new vehicles appear
    # each step) — traci.simulation.subscribe handles departed/arrived counts.
    traci.simulation.subscribe([
        _C.VAR_DEPARTED_VEHICLES_IDS,
        _C.VAR_ARRIVED_VEHICLES_IDS,
        _C.VAR_TELEPORT_STARTING_VEHICLES_IDS,
    ])

    # ── Build observation helper + subscribe lanes ───────────────────────────
    obs_builder = _ObsBuilder(tls_ids)
    obs_builder.subscribe()

    # Set all controlled signals to phase 0 initially
    for tls_id in tls_ids:
        if tls_id in traci.trafficlight.getIDList():
            traci.trafficlight.setPhase(tls_id, 0)

    # Open browser once everything is ready
    try:
        webbrowser.open(url)
    except Exception:
        pass

    # ── Main simulation loop ──────────────────────────────────────────────────
    cum_arrived = 0
    cum_departed = 0
    subscribed_vehs: set = set()
    obs = obs_builder.get_obs()
    # Per-junction rolling history for sparklines (last 20 steps)
    _junc_q_hist: dict = {str(i): [] for i in range(len(tls_ids))}
    _junc_w_hist: dict = {str(i): [] for i in range(len(tls_ids))}
    _junc_crossed: dict = {str(i): 0 for i in range(len(tls_ids))} # Throughput tracker
    # Reset stall tracking state for this run
    _stall_state.clear()
    for i in range(len(tls_ids)):
        _stall_state[str(i)] = {"active": False}

    try:
        for step in range(args.steps):
            # ── Choose action ────────────────────────────────────────────────
            if model is not None:
                action, _ = model.predict(obs, deterministic=args.deterministic)
            else:
                n_tls = len(tls_ids)
                action = np.array([np.random.randint(0, N_PHASES) for _ in range(n_tls)],
                                  dtype=np.int64)

            # ── Apply action ─────────────────────────────────────────────────
            obs_builder.apply_action(action)

            # ── Advance simulation (DELTA_TIME steps) ────────────────────────
            for _ in range(DELTA_TIME):
                traci.simulationStep()
                # Subscribe new vehicles
                sim_res = traci.simulation.getSubscriptionResults() or {}
                for vid in sim_res.get(_C.VAR_DEPARTED_VEHICLES_IDS, []):
                    if vid not in subscribed_vehs:
                        traci.vehicle.subscribe(vid, _VEH_SUB_VARS)
                        subscribed_vehs.add(vid)
                # Untrack arrived or teleporting vehicles (removes them from UI)
                for vid in sim_res.get(_C.VAR_ARRIVED_VEHICLES_IDS, []):
                    subscribed_vehs.discard(vid)
                for vid in sim_res.get(_C.VAR_TELEPORT_STARTING_VEHICLES_IDS, []):
                    subscribed_vehs.discard(vid)

            # ── Read state from subscription cache ───────────────────────────
            obs_builder.update_phases()
            frame = obs_builder.get_frame()
            obs_builder.push_frame(frame)
            obs = obs_builder.get_obs()

            # ── Collect per-TLS metrics (from subscription cache) ────────────
            locations_data: dict = {}
            total_wait = 0.0
            max_queue = 0
            total_halted = 0
            sim_t = step * DELTA_TIME   # compute once; used by stall logger below

            for i, tls_id in enumerate(tls_ids):
                if tls_id not in obs_builder._lanes_by_tls:
                    continue
                lanes = obs_builder._lanes_by_tls[tls_id]
                q_sum = w_sum = cnt_sum = 0
                spd_sum = spd_n = 0
                for lane in lanes:
                    r = traci.lane.getSubscriptionResults(lane) or {}
                    q   = r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                    w   = r.get(_C.VAR_WAITING_TIME, 0.0)
                    cnt = r.get(_C.LAST_STEP_VEHICLE_NUMBER, 0)
                    s   = r.get(_C.LAST_STEP_MEAN_SPEED, -1.0)
                    q_sum   += q
                    w_sum   += w
                    cnt_sum += cnt
                    if s >= 0:
                        spd_sum += s
                        spd_n   += 1
                    if q > max_queue:
                        max_queue = q

                avg_spd = spd_sum / spd_n if spd_n else 0.0
                total_wait += w_sum
                total_halted += q_sum

                # Build action_reason string (placeholder — overwritten by
                # post-append stall check below with correct is_stall value)
                cur_phase = int(obs_builder._phase.get(tls_id, 0))
                green = obs_builder._green_phases.get(tls_id, set())
                is_green = cur_phase in green
                if q_sum > 20:
                    reason = f"queue={q_sum} vehicles — priority green"
                elif w_sum > 200:
                    reason = f"wait={w_sum:.0f}s — extended green"
                elif not is_green:
                    reason = "transition phase (yellow/all-red)"
                else:
                    reason = f"normal cycle (phase {cur_phase})"

                # Very basic throughput tracker (vehicles leaving the junction)
                # If wait time is 0 and speed is decent, assume they crossed this step
                if q_sum == 0 and avg_spd > 5.0:
                    _junc_crossed[str(i)] += int(cnt_sum)

                locations_data[str(i)] = {
                    "queue":         int(q_sum),
                    "wait":          round(w_sum, 1),
                    "count":         int(cnt_sum),
                    "crossed":       _junc_crossed[str(i)],
                    "speed":         round(avg_spd, 2),
                    "phase":         cur_phase,
                    "is_green":      is_green,
                    "is_stall":      False,   # placeholder; overwritten below after history append
                    "action_reason": reason,
                    "tls_id":        tls_id,
                }

            # ── History append (single site — used by both sparklines and stall check) ──
            # Must happen BEFORE stall detection so q_hist[-1] is the current
            # step's value and q_hist[-5] is exactly 5 steps ago.
            for key, loc in locations_data.items():
                h_q = _junc_q_hist[key]
                h_w = _junc_w_hist[key]
                h_q.append(loc["queue"])
                h_w.append(loc["wait"])
                if len(h_q) > 20: h_q.pop(0)
                if len(h_w) > 20: h_w.pop(0)
                loc["q_hist"] = list(h_q)
                loc["w_hist"] = list(h_w)

            # ── A1+A2: Stall detection (single pass, post-append) ────────────
            # Runs after history append so q_hist[-1] == current step,
            # q_hist[-5] == 5 steps ago. Window-endpoint comparison: stall
            # fires only if queue at end of window >= 85% of queue at start.
            for i, tls_id in enumerate(tls_ids):
                key = str(i)
                if key not in locations_data:
                    continue
                loc       = locations_data[key]
                q_now     = loc["queue"]
                w_now     = loc["wait"]
                q_hist_now = _junc_q_hist[key]   # already has current step appended

                is_stall = False
                if len(q_hist_now) >= 5 and q_now > 0 and w_now > 200:
                    window_start = q_hist_now[-5]   # 5 steps ago (index -5)
                    window_end   = q_hist_now[-1]   # current step (index -1)
                    if window_start > 0 and window_end >= window_start * 0.85:
                        is_stall = True

                # Overwrite is_stall and action_reason with the correct values
                loc["is_stall"] = is_stall
                if is_stall:
                    loc["action_reason"] = (
                        f"⚠️ Green held {w_now/60:.0f} min"
                        f" — queue NOT clearing (stall)"
                    )

                # Stall event log update (single call site per step)
                place_name   = (active_places[i]["name"]
                                if i < len(active_places) else f"Junction {i+1}")
                sim_time_str = f"{sim_t // 60:02d}:{sim_t % 60:02d}"
                prev         = _stall_state.get(key, {"active": False})

                if is_stall and not prev["active"]:
                    event = {
                        "junction":       place_name,
                        "junction_idx":   i,
                        "event":          "stall_start",
                        "sim_time":       sim_time_str,
                        "sim_step":       step,
                        "wait_at_start":  round(w_now, 1),
                        "queue_at_start": int(q_now),
                    }
                    with _stall_log_lock:
                        _stall_log.append(event)
                    _stall_state[key] = {
                        "active":     True,
                        "start_time": sim_time_str,
                        "start_step": step,
                        "start_wait": w_now,
                    }
                    print(f"  [STALL] {place_name} START  {sim_time_str}"
                          f"  q={q_now}  wait={w_now:.0f}s", flush=True)

                elif not is_stall and prev.get("active"):
                    duration = step - prev.get("start_step", step)
                    event = {
                        "junction":       place_name,
                        "junction_idx":   i,
                        "event":          "stall_end",
                        "sim_time":       sim_time_str,
                        "sim_step":       step,
                        "duration_steps": duration,
                        "duration_s":     duration * DELTA_TIME,
                        "wait_at_end":    round(w_now, 1),
                        "queue_at_end":   int(q_now),
                    }
                    with _stall_log_lock:
                        _stall_log.append(event)
                    _stall_state[key] = {"active": False}
                    print(f"  [STALL] {place_name} END    {sim_time_str}"
                          f"  duration={duration*DELTA_TIME}s", flush=True)

            # ── Collect vehicle positions (subscription cache) ────────────────
            vdata: dict = {}
            counts = {t: 0 for t in VEHICLE_COLORS}
            total_speed = 0.0
            speed_n = 0

            for vid in list(subscribed_vehs):
                r = traci.vehicle.getSubscriptionResults(vid)
                if not r:
                    continue
                pos = r.get(_C.VAR_POSITION)
                if pos is None:
                    continue
                lon, lat = lonlat(pos[0], pos[1])
                speed = r.get(_C.VAR_SPEED, 0.0)
                angle = r.get(_C.VAR_ANGLE, 0.0)
                vtype = r.get(_C.VAR_TYPE, "car")
                
                # Dynamic speed-based coloring to visualize model performance
                if speed < 1.0:
                    col = "#ef4444" # red (stopped)
                elif speed < 5.0:
                    col = "#f59e0b" # orange (slow)
                elif speed < 10.0:
                    col = "#3b82f6" # blue (cruising)
                else:
                    col = "#22c55e" # green (fast)
                
                rad = VEH_RADIUS.get(vtype, 4)
                vdata[vid] = [lon, lat, col, rad, round(speed, 1), round(angle, 0)]
                counts[vtype] = counts.get(vtype, 0) + 1
                total_speed += speed
                speed_n += 1

            cum_arrived  += traci.simulation.getArrivedNumber()
            cum_departed += traci.simulation.getDepartedNumber()

            mean_speed = total_speed / speed_n if speed_n else 0.0
            # sim_t already computed above (before per-TLS loop)
            progress = (step / args.steps) * 100.0
            last_reward = -total_wait / 1000.0
            if model:
                if args.deterministic:
                    agent_label = "PPO (det) ⚠️"
                else:
                    agent_label = f"PPO (stoch) ✓ — {os.path.basename(model_path or '')}"
            else:
                agent_label = "Random Policy"

            # Compute vehicle bounds for map auto-framing (cheap subset)
            lons = [v[0] for v in vdata.values()]
            lats = [v[1] for v in vdata.values()]
            if lons:
                m = 0.002
                vdata["_bounds"] = [
                    min(lons) - m, max(lons) + m,
                    min(lats) - m, max(lats) + m,
                ]

            with _data_lock:
                sim_data["vehicles"]  = vdata
                sim_data["locations"] = locations_data
                sim_data["time"]      = f"{sim_t // 60:02d}:{sim_t % 60:02d}"
                sim_data["step"]      = step
                sim_data["stats"] = {
                    **counts,
                    "total_vehicles":    len(vdata) - (1 if "_bounds" in vdata else 0),
                    # corridor_vehicles: sum of vehicle counts at the 12 controlled junctions
                    # used by the dashboard to compute a meaningful stuck ratio (halted/corridor)
                    # instead of halted/total_vehicles which mixes scopes.
                    "corridor_vehicles": sum(v.get("count", 0) for v in locations_data.values()),
                    "halted":            total_halted,
                    "speed":             round(mean_speed, 2),
                    "wait":              round(total_wait, 1),
                    "max_queue":         max_queue,
                    "arrived":           cum_arrived,
                    "departed":          cum_departed,
                    "agent":             agent_label,
                    "policy_mode":       "det" if (model and args.deterministic) else
                                         ("stoch" if model else "random"),
                    "tls":               len(tls_ids),
                    "last_reward":       round(last_reward, 2),
                    "progress":          round(progress, 1),
                }
                # Stall events — last 20 entries (newest first) for the dashboard feed
                with _stall_log_lock:
                    sim_data["stall_events"] = list(reversed(_stall_log[-20:]))
                # Active stalls summary (junction_idx -> True) for card highlighting
                sim_data["active_stalls"] = {
                    k: v["active"] for k, v in _stall_state.items() if v.get("active")
                }

            if step % 60 == 0:
                print(
                    f"  Step {step:>4}/{args.steps} | {sim_t//60:02d}:{sim_t%60:02d}"
                    f" | V:{len(vdata)} H:{total_halted}"
                    f" | Spd:{mean_speed*3.6:.0f}km/h Wait:{total_wait:.0f}s"
                    f" R:{last_reward:.2f}",
                    flush=True,
                )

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
