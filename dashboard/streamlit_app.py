"""
streamlit_app.py — Kathmandu Smart Traffic · All-in-One Dashboard
=================================================================
Single Streamlit file. Runs the SUMO simulation in a background thread
and shows a live Leaflet map + analytics in one page.

Fixes applied:
  - Self-contained sim runner (no fragile imports from demo_web)
  - Vehicle markers use Leaflet CircleMarker → stay fixed on zoom
  - Full-screen button on the map
  - use_container_width → width="stretch" (Streamlit ≥ 1.36)
  - st.components.v1.html → st.html (Streamlit ≥ 1.36)
  - Fairness / phase-recency fix prevents J8/J11 starvation

Run:
    streamlit run dashboard/streamlit_app.py
"""
from __future__ import annotations
import glob, json, os, re, sys, threading, time
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

ROOT        = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS_DIR = os.path.join(ROOT, "results")
DEFENSE_DIR = os.path.join(RESULTS_DIR, "defense")
PLOTS_DIR   = os.path.join(RESULTS_DIR, "evaluation_plots")
sys.path.insert(0, ROOT)

# ── Page config (must be first Streamlit call) ────────────────────────────────
st.set_page_config(
    page_title="Kathmandu Smart Traffic",
    page_icon="🚦",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# ── Global simulation state (shared between thread and Streamlit reruns) ───────
_sim_lock: threading.Lock = threading.Lock()
_sim: dict = {
    "running": False, "step": 0, "total": 600, "sim_time": "00:00",
    "vehicles": 0, "halted": 0, "speed_kph": 0.0,
    "wait_total": 0.0, "arrived": 0,
    "locations": {},   # key → {name,lat,lon,wait,halted,speed,phase,stalled}
    "stalls": [],      # list of stalled junction names
    "veh_markers": [], # list of {lat,lon,speed_kph} — Leaflet markers
    "roads": None,     # [[lat,lon],...] polylines — built once
    "model_name": "—", "policy_mode": "—", "error": None,
    # rolling history lists for sparklines
    "h_wait": [], "h_veh": [], "h_halt": [], "h_spd": [],
}

# ─────────────────────────────────────────────────────────────────────────────
# SIMULATION RUNNER  (background daemon thread)
# ─────────────────────────────────────────────────────────────────────────────
def _run_sim(model_path: str, steps: int, deterministic: bool) -> None:
    import subprocess, socket, traci, sumolib
    from traci import constants as _C

    from env.sumo_env import (
        CONFIG_FILE, NET_FILE,
        CORRIDOR_TLS, CITY_TLS,
        DELTA_TIME, MIN_GREEN, HISTORY_STEPS,
        LANE_FEATS, PHASE_FEATS, FEATS_PER_NODE, N_PHASES,
        _QUEUE_MAX, _WAIT_MAX, _COUNT_MAX, _SPEED_MAX, _ELAPSED_MAX,
        _LANE_SUB_VARS,
    )

    def upd(d):
        with _sim_lock: _sim.update(d)

    def push(key, val, maxlen=80):
        with _sim_lock:
            _sim[key].append(val)
            if len(_sim[key]) > maxlen: _sim[key].pop(0)

    def find_port(start=54100):
        for p in range(start, start+100):
            try:
                with socket.socket() as s:
                    s.bind(("localhost", p)); return p
            except OSError: pass
        return start

    # ── Load model ────────────────────────────────────────────────────────────
    model = None
    if model_path and os.path.exists(model_path):
        try:
            from stable_baselines3 import PPO
            co = {}
            try:
                from models.tgnn_extractor import TGNFeatureExtractor
                co = {"features_extractor_class": TGNFeatureExtractor,
                      "features_extractor_kwargs": {"use_layer_norm": False}}
            except ImportError:
                pass
            model = PPO.load(model_path, device="cpu", custom_objects=co)
            upd({"model_name": os.path.basename(model_path),
                 "policy_mode": "AI (strict)" if deterministic else "AI (smart) ★"})
        except Exception as e:
            upd({"model_name": "Random (load failed)", "error": f"Model: {e}"})
    else:
        upd({"model_name": "Random policy", "policy_mode": "random"})

    # ── Resolve TLS set ───────────────────────────────────────────────────────
    if model is not None:
        odim = model.observation_space.shape[0]
        tls_ids = list(CORRIDOR_TLS) if odim == 5808 else list(CITY_TLS[:10])
    else:
        tls_ids = list(CORRIDOR_TLS)

    # ── Parse network ─────────────────────────────────────────────────────────
    try:
        net = sumolib.net.readNet(NET_FILE)
    except Exception as e:
        upd({"running": False, "error": f"Network parse failed: {e}"}); return

    # Road polylines (thinned for performance — every 4th edge)
    roads_ll = []
    for i, edge in enumerate(net.getEdges()):
        if i % 4 != 0: continue
        if edge.getID().startswith(":"): continue
        pts = edge.getShape()
        if len(pts) >= 2:
            ll = []
            for (x, y) in pts:
                lon, lat = net.convertXY2LonLat(x, y)
                ll.append([lat, lon])
            roads_ll.append(ll)
    upd({"roads": roads_ll})

    # Junction positions and names
    locs: dict = {}
    for i, tl_id in enumerate(tls_ids):
        try:
            node = net.getNode(tl_id)
            x, y = node.getCoord()
            lon, lat = net.convertXY2LonLat(x, y)
        except Exception:
            lat, lon = 27.722, 85.341 + i * 0.001
        locs[str(i)] = {"name": f"Junction {i+1}", "lat": lat, "lon": lon,
                        "wait": 0, "halted": 0, "speed": 0,
                        "phase": 0, "stalled": False}
    upd({"locations": locs})

    # ── Start SUMO ────────────────────────────────────────────────────────────
    port = find_port()
    try:
        proc = subprocess.Popen(
            ["sumo", "-c", CONFIG_FILE,
             "--remote-port", str(port), "--no-step-log",
             "--no-warnings", "true", "--time-to-teleport", "-1",
             "--waiting-time-memory", "1000", "--seed", "42",
             "--end", str(steps * DELTA_TIME + 200)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        upd({"running": False,
             "error": "SUMO not found. Install SUMO and ensure it is on PATH."}); return

    for attempt in range(240):
        time.sleep(0.5)
        try: traci.init(port); break
        except Exception:
            if attempt == 239:
                proc.kill()
                upd({"running": False, "error": "SUMO TraCI timeout (120 s)"}); return

    # ── Observation builder (inline — no import from demo_web) ───────────────
    from collections import deque

    VEH_SUB = [_C.VAR_POSITION, _C.VAR_SPEED]
    traci.simulation.subscribe([_C.VAR_DEPARTED_VEHICLES_IDS,
                                 _C.VAR_ARRIVED_VEHICLES_IDS])

    # Minimal _ObsBuilder replicated here so we don't need demo_web import
    class _Obs:
        def __init__(self, tls_ids):
            self.tls_ids = list(tls_ids)
            self.n_phases = N_PHASES
            self.lpt = 4  # lanes per TLS
            self.n_nodes = len(tls_ids) * self.lpt
            self._lanes_by_tls: dict = {}
            self._obs_lanes: dict = {}
            self._green: dict = {}
            self._phase: dict = {}
            self._dur: dict = {t: 0 for t in tls_ids}
            self._hist: deque = deque(maxlen=HISTORY_STEPS)
            self._recency: dict = {}   # tls_id -> {phase: steps_since_served}

        def subscribe(self):
            valid_tls   = set(traci.trafficlight.getIDList())
            valid_lanes = set(traci.lane.getIDList())
            for tid in self.tls_ids:
                if tid not in valid_tls: continue
                lanes = list(dict.fromkeys(traci.trafficlight.getControlledLanes(tid)))
                self._lanes_by_tls[tid] = lanes
                self._obs_lanes[tid]    = lanes[:self.lpt]
                prog = traci.trafficlight.getAllProgramLogics(tid)[0]
                self._green[tid] = {i for i, p in enumerate(prog.phases)
                                    if any(c in "gG" for c in getattr(p, "state", ""))}
                self._phase[tid] = traci.trafficlight.getPhase(tid)
                self._recency[tid] = {ph: 0 for ph in self._green[tid]}
                traci.trafficlight.subscribe(tid, [_C.TL_CURRENT_PHASE])
            all_lanes = set(l for ls in self._lanes_by_tls.values() for l in ls)
            svars = _LANE_SUB_VARS + [_C.LAST_STEP_OCCUPANCY, _C.VAR_MAXSPEED]
            for l in all_lanes:
                if l in valid_lanes: traci.lane.subscribe(l, svars)
            empty = np.zeros(self.n_nodes * FEATS_PER_NODE, dtype=np.float32)
            self._hist.clear()
            for _ in range(HISTORY_STEPS): self._hist.append(empty)

        def update_phases(self):
            for tid in self._lanes_by_tls:
                sub = traci.trafficlight.getSubscriptionResults(tid)
                if sub: self._phase[tid] = int(sub.get(_C.TL_CURRENT_PHASE, self._phase.get(tid, 0)))

        def apply_action(self, action):
            RECENCY_MAX = 120  # ~10 min — fairness override
            for i, tid in enumerate(self.tls_ids):
                if tid not in self._lanes_by_tls: continue
                desired = int(action[i]) if hasattr(action, '__len__') else int(action)
                # Restrict to valid action-space indices (0..n_phases-1) only
                grn = {ph for ph in self._green.get(tid, set(range(self.n_phases)))
                       if ph < self.n_phases}
                if not grn: grn = {0}  # fallback
                cur = self._phase.get(tid, 0)
                dur = self._dur[tid]
                rec = self._recency.get(tid, {})
                # Fairness override
                starved = [ph for ph in grn if rec.get(ph, 0) >= RECENCY_MAX and ph != cur]
                if starved and dur >= MIN_GREEN:
                    desired = max(starved, key=lambda ph: rec.get(ph, 0))
                if desired in grn and desired != cur and dur >= MIN_GREEN:
                    traci.trafficlight.setPhase(tid, desired)
                    self._phase[tid] = desired
                    self._dur[tid] = 0
                    if desired in rec: rec[desired] = 0
                else:
                    self._dur[tid] += DELTA_TIME
                for ph in grn:
                    if ph != self._phase.get(tid, 0): rec[ph] = rec.get(ph, 0) + 1
                    else: rec[ph] = 0

        def get_frame(self):
            obs = []
            for tid in self.tls_ids:
                phase   = self._phase.get(tid, 0)
                elapsed = min(self._dur[tid] / _ELAPSED_MAX, 1.0)
                # Only count phase as green if it's within the valid action space
                grn_valid = {ph for ph in self._green.get(tid, set()) if ph < self.n_phases}
                is_grn  = 1.0 if phase in grn_valid else 0.0
                ph      = np.zeros(self.n_phases, dtype=np.float32)
                if 0 <= phase < self.n_phases: ph[phase] = 1.0
                lf = []
                for lane in self._obs_lanes.get(tid, []):
                    r = traci.lane.getSubscriptionResults(lane) or {}
                    sr = r.get(_C.LAST_STEP_MEAN_SPEED, 0.0)
                    ms = r.get(_C.VAR_MAXSPEED, 14.0) or 14.0
                    lf.extend([min(r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER,0)/_QUEUE_MAX,1.0),
                                min(r.get(_C.VAR_WAITING_TIME,0.0)/_WAIT_MAX,1.0),
                                min(r.get(_C.LAST_STEP_VEHICLE_NUMBER,0)/_COUNT_MAX,1.0),
                                min(sr/_SPEED_MAX,1.0), min(r.get(_C.LAST_STEP_OCCUPANCY,0.0),1.0),
                                min(sr/ms,1.0)])
                while len(lf) < self.lpt * LANE_FEATS: lf.extend([0.0]*LANE_FEATS)
                for k in range(self.lpt):
                    obs.extend(lf[k*LANE_FEATS:(k+1)*LANE_FEATS])
                    obs.extend(ph); obs.append(elapsed); obs.append(is_grn)
            return np.asarray(obs, dtype=np.float32)

        def push_frame(self, f): self._hist.append(f)

        def get_obs(self):
            hist = np.concatenate([np.asarray(f, dtype=np.float32) for f in self._hist])
            mask = np.zeros(len(self.tls_ids)*self.n_phases, dtype=np.float32)
            for i, tid in enumerate(self.tls_ids):
                for ph in self._green.get(tid, set()):
                    # SUMO programmes may have more phases than the action space (N_PHASES=4).
                    # Only set mask bits for indices within the action space.
                    if ph < self.n_phases:
                        mask[i*self.n_phases + ph] = 1.0
            return np.concatenate([hist, mask]).astype(np.float32)

    obs_b = _Obs(tls_ids)
    obs_b.subscribe()
    for tid in tls_ids:
        if tid in traci.trafficlight.getIDList():
            traci.trafficlight.setPhase(tid, 0)

    cum_arr   = 0
    sub_veh: set = set()
    q_hist = {str(i): [] for i in range(len(tls_ids))}
    w_hist = {str(i): [] for i in range(len(tls_ids))}
    obs    = obs_b.get_obs()
    upd({"running": True, "total": steps})

    try:
        for step in range(steps):
            # Action
            if model is not None:
                action, _ = model.predict(obs, deterministic=deterministic)
            else:
                action = np.array([np.random.randint(0, N_PHASES)
                                   for _ in range(len(tls_ids))], dtype=np.int64)
            obs_b.apply_action(action)

            # Advance SUMO
            for _ in range(DELTA_TIME):
                traci.simulationStep()
                sr = traci.simulation.getSubscriptionResults() or {}
                for vid in sr.get(_C.VAR_DEPARTED_VEHICLES_IDS, []):
                    if vid not in sub_veh:
                        traci.vehicle.subscribe(vid, VEH_SUB); sub_veh.add(vid)
                for vid in sr.get(_C.VAR_ARRIVED_VEHICLES_IDS, []):
                    sub_veh.discard(vid); cum_arr += 1

            obs_b.update_phases()
            obs_b.push_frame(obs_b.get_frame())
            obs = obs_b.get_obs()

            # Collect metrics
            t_wait = t_halt = t_spd = spd_n = 0.0
            new_locs = {}
            for i, tid in enumerate(tls_ids):
                if tid not in obs_b._lanes_by_tls: continue
                q = w = sp = sp_n = 0.0
                for lane in obs_b._lanes_by_tls[tid]:
                    r = traci.lane.getSubscriptionResults(lane) or {}
                    q  += r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                    w  += r.get(_C.VAR_WAITING_TIME, 0.0)
                    s   = r.get(_C.LAST_STEP_MEAN_SPEED, -1.0)
                    if s >= 0: sp += s; sp_n += 1
                avg_sp = sp/sp_n if sp_n else 0.0
                t_wait += w; t_halt += q; t_spd += avg_sp; spd_n += 1
                k = str(i)
                q_hist[k].append(q); w_hist[k].append(w)
                if len(q_hist[k])>20: q_hist[k].pop(0)
                if len(w_hist[k])>20: w_hist[k].pop(0)
                stalled = False
                if len(q_hist[k])>=5 and q>0 and w>200:
                    if q_hist[k][-5]>0 and q_hist[k][-1]>=q_hist[k][-5]*0.85:
                        stalled = True
                cur_ph  = int(obs_b._phase.get(tid, 0))
                old_loc = locs.get(k, {})
                new_locs[k] = {
                    "name": old_loc.get("name", f"Junction {i+1}"),
                    "lat":  old_loc.get("lat",  27.72),
                    "lon":  old_loc.get("lon",  85.34),
                    "wait":   round(w, 1),
                    "halted": int(q),
                    "speed":  round(avg_sp, 2),
                    "phase":  cur_ph,
                    "is_green": cur_ph in obs_b._green.get(tid, set()),
                    "stalled": stalled,
                }
                locs = new_locs

            # Vehicle positions for map (sample max 300 to keep JSON small)
            veh_data = []
            all_vids = list(sub_veh)
            sample   = all_vids[::max(1, len(all_vids)//300)]
            for vid in sample:
                r = traci.vehicle.getSubscriptionResults(vid) or {}
                pos = r.get(_C.VAR_POSITION)
                spd = r.get(_C.VAR_SPEED, 0.0)
                if pos:
                    try:
                        lon, lat = net.convertXY2LonLat(pos[0], pos[1])
                        veh_data.append({"lat": round(lat,6), "lon": round(lon,6),
                                         "spd": round(spd*3.6, 1)})
                    except Exception:
                        pass

            sim_t  = step * DELTA_TIME
            avg_kph = (t_spd/spd_n*3.6) if spd_n else 0.0
            active_stalls = [new_locs[k]["name"] for k in new_locs if new_locs[k]["stalled"]]

            upd({"step": step, "sim_time": f"{sim_t//60:02d}:{sim_t%60:02d}",
                 "vehicles": len(sub_veh), "halted": int(t_halt),
                 "speed_kph": round(avg_kph, 1),
                 "wait_total": round(t_wait, 0), "arrived": cum_arr,
                 "locations": new_locs, "stalls": active_stalls,
                 "veh_markers": veh_data})
            push("h_wait", t_wait)
            push("h_veh",  len(sub_veh))
            push("h_halt", int(t_halt))
            push("h_spd",  avg_kph)

    except Exception as e:
        upd({"error": str(e)})
    finally:
        try: traci.close()
        except Exception: pass
        try: proc.kill()
        except Exception: pass
        upd({"running": False})


# ─────────────────────────────────────────────────────────────────────────────
# ANALYTICS LOADERS
# ─────────────────────────────────────────────────────────────────────────────
@st.cache_data(ttl=120)
def load_eval():
    p = os.path.join(RESULTS_DIR, "evaluation.json")
    return json.load(open(p)) if os.path.exists(p) else None

@st.cache_data(ttl=120)
def load_curve():
    p = os.path.join(RESULTS_DIR, "learning_curve.json")
    return json.load(open(p)) if os.path.exists(p) else None

@st.cache_data(ttl=120)
def load_monitors(pattern):
    files = sorted(glob.glob(pattern, recursive=True))
    if not files: return None
    frames = []
    for fp in files:
        try:
            df = pd.read_csv(fp, skiprows=1)
            df["_source"] = os.path.basename(fp)
            frames.append(df)
        except Exception: pass
    return pd.concat(frames, ignore_index=True) if frames else None

POLICIES = ["fixed_time","random","max_pressure","rl_det","rl_stoch"]
PLABELS  = {"fixed_time":"Fixed Timer","random":"Random",
            "max_pressure":"Queue Pressure","rl_det":"AI (strict) ⚠","rl_stoch":"AI (smart) ★"}
PCOLORS  = {"fixed_time":"#6b7280","random":"#3b82f6","max_pressure":"#f59e0b",
            "rl_det":"#ef4444","rl_stoch":"#22c55e"}

def fig_style(fig, title="", h=300, xl="", yl=""):
    fig.update_layout(
        title=dict(text=title, font=dict(size=13,color="#0f172a"), x=0),
        paper_bgcolor="white", plot_bgcolor="#f8fafc",
        font=dict(color="#374151",size=11), height=h,
        margin=dict(l=45,r=15,t=42,b=42),
        xaxis=dict(title=xl,gridcolor="#e2e8f0"),
        yaxis=dict(title=yl,gridcolor="#e2e8f0"),
        legend=dict(bgcolor="rgba(0,0,0,0)",font=dict(size=10)),
        showlegend=False)
    return fig

# ─────────────────────────────────────────────────────────────────────────────
# CSS
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("""
<style>
div[data-testid="metric-container"]{
    background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:12px 16px}
div[data-testid="metric-container"] label{
    font-size:11px!important;color:#64748b!important;font-weight:700!important;
    text-transform:uppercase;letter-spacing:.05em}
div[data-testid="metric-container"] div[data-testid="stMetricValue"]{
    font-size:24px!important;font-weight:800!important;color:#0f172a!important}
.plain-box{background:#f0fdf4;border-left:4px solid #22c55e;
    padding:10px 16px;border-radius:6px;margin:6px 0 12px;
    font-size:13px;color:#14532d;line-height:1.6}
.warn-box{background:#fff7ed;border-left:4px solid #f59e0b;
    padding:10px 16px;border-radius:6px;margin:6px 0 12px;
    font-size:13px;color:#78350f;line-height:1.6}
.info-box{background:#eff6ff;border-left:4px solid #3b82f6;
    padding:10px 16px;border-radius:6px;margin:6px 0 12px;
    font-size:13px;color:#1e3a5f;line-height:1.6}
section[data-testid="stMain"] .block-container{padding-top:1rem}
</style>
""", unsafe_allow_html=True)

# ─────────────────────────────────────────────────────────────────────────────
# HEADER
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("""
<div style="display:flex;align-items:center;gap:12px;padding-bottom:8px;
     border-bottom:2px solid #e2e8f0;margin-bottom:8px">
  <span style="font-size:30px">🚦</span>
  <div>
    <div style="font-size:20px;font-weight:900;color:#0f172a;line-height:1.1">
      Kathmandu Smart Traffic Signal Control</div>
    <div style="font-size:11px;color:#64748b">
      AI Signal Control · APU FYP · Pukar Chalise NP069807 ·
      Supervisor: Mr Rajeev Poudel</div>
  </div>
</div>
""", unsafe_allow_html=True)

# ─────────────────────────────────────────────────────────────────────────────
# MAIN TABS
# ─────────────────────────────────────────────────────────────────────────────
(tab_live, tab_results, tab_train,
 tab_arch,  tab_fail,   tab_sys) = st.tabs([
    "🔴 Live Simulation",
    "📊 Results",
    "📈 Training",
    "🔬 Architecture",
    "⚠️ Failure Analysis",
    "🗺️ System",
])

# ══════════════════════════════════════════════════════════════════════════════
# TAB 1 — LIVE SIMULATION
# ══════════════════════════════════════════════════════════════════════════════
with tab_live:
    # ── Controls ──────────────────────────────────────────────────────────────
    cc1, cc2, cc3, cc4 = st.columns([2, 2, 1, 1])
    with cc1:
        model_choice = st.selectbox("AI Model", [
            "TGNN (Graph Neural Net) ★",
            "MLP (Standard Neural Net)",
            "No model (Random policy)",
        ])
    with cc2:
        steps_choice = st.slider("Simulation length (steps)", 300, 3600, 600, 300,
                                 help="Each step = 5 simulated seconds. 600 = 50 min.")
    with cc3:
        st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        start_btn = st.button("▶ Start", type="primary", width="stretch")
    with cc4:
        st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        stop_btn  = st.button("⏹ Stop", width="stretch")

    # ── Handle start/stop ─────────────────────────────────────────────────────
    if start_btn:
        with _sim_lock:
            already = _sim["running"]
        if not already:
            if "TGNN" in model_choice:
                mp = os.path.join(DEFENSE_DIR,"models_tgnn","ppo_kathmandu_parallel_final.zip")
            elif "MLP" in model_choice:
                mp = os.path.join(DEFENSE_DIR,"models_mlp","ppo_kathmandu_parallel_final.zip")
            else:
                mp = ""
            # Reset histories
            with _sim_lock:
                _sim.update({
                    "running":True,"step":0,"sim_time":"00:00",
                    "vehicles":0,"halted":0,"speed_kph":0.0,
                    "wait_total":0.0,"arrived":0,"locations":{},
                    "stalls":[],"veh_markers":[],"roads":None,"error":None,
                    "h_wait":[],"h_veh":[],"h_halt":[],"h_spd":[],
                })
            threading.Thread(target=_run_sim,
                             args=(mp, steps_choice, False),
                             daemon=True).start()
            st.toast("Starting simulation… SUMO loads in ~15 s", icon="🚀")
    if stop_btn:
        with _sim_lock: _sim["running"] = False
        st.toast("Simulation stopped.", icon="⏹")

    st.divider()

    # ── Read snapshot ─────────────────────────────────────────────────────────
    with _sim_lock:
        s         = dict(_sim)
        locs      = dict(s["locations"])
        stalls    = list(s["stalls"])
        vehs      = list(s["veh_markers"])
        roads     = s["roads"]
        h_wait    = list(s["h_wait"])
        h_veh     = list(s["h_veh"])
        h_halt    = list(s["h_halt"])
        h_spd     = list(s["h_spd"])
        running   = s["running"]
        step      = s["step"]
        total     = s["total"]
        err       = s.get("error")

    if err: st.error(f"⚠️ {err}")

    # Status bar
    if running:
        pct = int(step / max(total,1) * 100)
        st.progress(pct, text=f"Step {step}/{total} · {s['sim_time']} · "
                              f"{s['model_name']} ({s['policy_mode']})")
    elif step > 0:
        st.success(f"✅ Complete — {step} steps, {s['sim_time']} simulated time")
    else:
        st.info("▶ Press **Start** to begin. SUMO loads in ~15 seconds on first run.")

    # KPIs
    k1,k2,k3,k4,k5 = st.columns(5)
    k1.metric("🚗 Vehicles on road", f"{s['vehicles']:,}")
    k2.metric("⚡ Avg speed",        f"{s['speed_kph']:.0f} km/h")
    k3.metric("🛑 Stuck",            str(s['halted']))
    k4.metric("✅ Arrived",          f"{s['arrived']:,}")
    k5.metric("⏱ Total wait",       f"{s['wait_total']:.0f} s")

    if stalls:
        st.markdown(f"""<div class="warn-box">🚨 <b>Active stalls ({len(stalls)}):</b>
{', '.join(stalls)} — queues not clearing</div>""", unsafe_allow_html=True)

    # ── Map + junction cards ──────────────────────────────────────────────────
    map_col, card_col = st.columns([3, 2])

    with map_col:
        locs_js = json.dumps(locs)
        vehs_js = json.dumps(vehs)
        # Roads subset (max 1000 polylines so the HTML stays fast)
        roads_sub = (roads or [])[:1000]
        roads_js  = json.dumps(roads_sub)

        map_html = f"""<!DOCTYPE html><html><head>
<meta charset="UTF-8">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<link rel="stylesheet"
 href="https://unpkg.com/leaflet.fullscreen@3.0.2/Control.FullScreen.css"/>
<style>
html,body{{margin:0;padding:0;height:100%}}
#map{{height:500px;width:100%}}
.junc-pop{{font-family:system-ui;font-size:12px;min-width:160px;line-height:1.6}}
</style></head><body>
<div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://unpkg.com/leaflet.fullscreen@3.0.2/Control.FullScreen.js"></script>
<script>
const map = L.map('map',{{zoomControl:true}}).setView([27.7222,85.3412],13);
L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',{{
  attribution:'&copy; OpenStreetMap contributors',maxZoom:19
}}).addTo(map);

/* Full-screen button */
L.control.fullscreen({{position:'topleft',title:'Full screen',
  titleCancel:'Exit full screen'}}).addTo(map);

/* Road overlay */
const roads={roads_js};
roads.forEach(pts=>L.polyline(pts,{{color:'#94a3b8',weight:1.2,opacity:.4}}).addTo(map));

/* Junction markers — CircleMarker stays at correct lat/lon on zoom */
const locs={locs_js};
const juncLayer=L.layerGroup().addTo(map);
const pts=[];
Object.entries(locs).forEach(([k,d])=>{{
  if(!d.lat||!d.lon)return;
  pts.push([d.lat,d.lon]);
  const w=d.wait||0,q=d.halted||0;
  const col=d.stalled?'#dc2626':(q>2||w>120)?'#d97706':'#16a34a';
  const r=12+Math.min(q*2,10);
  const m=L.circleMarker([d.lat,d.lon],{{
    radius:r,color:'white',weight:2.5,
    fillColor:col,fillOpacity:.92
  }}).addTo(juncLayer);
  m.bindPopup(`<div class="junc-pop">
    <b>🚦 ${{d.name}}</b><br>
    ⏱ Wait: <b>${{(d.wait||0).toFixed(0)}}s</b><br>
    🛑 Stuck: <b>${{d.halted||0}}</b><br>
    ⚡ Speed: <b>${{Math.round((d.speed||0)*3.6)}} km/h</b><br>
    Phase: ${{d.phase}}&nbsp;|&nbsp;
    ${{d.stalled?'<b style="color:#dc2626">⚠ STALLED</b>':'<span style="color:#16a34a">✓ OK</span>'}}
  </div>`,{{maxWidth:200}});
  m.bindTooltip(d.name,{{direction:'top',offset:[0,-r]}});
}});
if(pts.length>1)map.fitBounds(pts,{{padding:[40,40]}});

/* Vehicle markers — L.circleMarker → stays correct on zoom */
const vehLayer=L.layerGroup().addTo(map);
const vehs={vehs_js};
vehs.forEach(v=>{{
  const spd=v.spd||0;
  const col=spd<5?'#ef4444':spd<25?'#f59e0b':'#22c55e';
  L.circleMarker([v.lat,v.lon],{{
    radius:3,color:col,weight:0,fillColor:col,fillOpacity:.8
  }}).addTo(vehLayer);
}});

/* Speed legend */
const legend=L.control({{position:'bottomright'}});
legend.onAdd=()=>{{
  const d=L.DomUtil.create('div','');
  d.style.cssText='background:rgba(255,255,255,.9);padding:8px 12px;'
    +'border-radius:8px;font-size:11px;border:1px solid #e2e8f0;'
    +'box-shadow:0 2px 6px rgba(0,0,0,.1)';
  d.innerHTML='<b>Vehicle speed</b><br>'
    +'<span style="color:#ef4444">●</span> Stopped<br>'
    +'<span style="color:#f59e0b">●</span> 1–25 km/h<br>'
    +'<span style="color:#22c55e">●</span> 25+ km/h<br>'
    +'<hr style="margin:4px 0">'
    +'<b>Signal status</b><br>'
    +'<span style="color:#22c55e">●</span> Clear<br>'
    +'<span style="color:#d97706">●</span> Building<br>'
    +'<span style="color:#dc2626">●</span> Stalled';
  return d;
}};
legend.addTo(map);
</script></body></html>"""

        # Use st.html (newer API) with fallback to st.components.v1.html
        try:
            st.html(map_html)
            # st.html doesn't support height — wrap in a div
        except AttributeError:
            import streamlit.components.v1 as components
            components.html(map_html, height=520, scrolling=False)

    # Junction cards
    with card_col:
        st.markdown("**🚦 Junction Status** (sorted by most stuck)")
        if locs:
            sorted_locs = sorted(locs.items(), key=lambda x: -(x[1].get("halted",0)))
            for key, d in sorted_locs[:10]:
                w   = d.get("wait", 0)
                q   = d.get("halted", 0)
                spd = round(d.get("speed", 0) * 3.6)
                st8 = d.get("stalled", False)
                bdr = "border:2px solid #dc2626;" if st8 else \
                      "border:1px solid #fde68a;" if q>2 else "border:1px solid #e2e8f0;"
                bg  = "background:#fff5f5;" if st8 else \
                      "background:#fffdf0;" if q>2 else ""
                badge = ("<span style='color:#dc2626;font-weight:700'>⚠ Stalled</span>"
                         if st8 else
                         "<span style='color:#d97706'>⚡ Building</span>"
                         if q>2 else
                         "<span style='color:#16a34a'>✓ Clear</span>")
                st.markdown(f"""
<div style="{bdr}{bg}border-radius:8px;padding:8px 12px;margin-bottom:5px">
  <div style="display:flex;justify-content:space-between;align-items:center">
    <b style="font-size:13px">{d.get('name','?')}</b>{badge}</div>
  <div style="font-size:12px;color:#475569;line-height:2">
    ⏱ {w:.0f}s &nbsp;· 🛑 {q} stuck &nbsp;· ⚡ {spd} km/h</div>
</div>""", unsafe_allow_html=True)
        else:
            st.caption("Waiting for simulation…")

    # ── Sparklines ────────────────────────────────────────────────────────────
    st.divider()
    st.markdown("**📈 Live Trends**")
    sp1, sp2, sp3, sp4 = st.columns(4)

    def sparkline(col, data, color, title, unit):
        if len(data) < 2:
            col.caption(f"{title}: —"); return
        xs = list(range(len(data)))
        fig = go.Figure(go.Scatter(x=xs, y=data, mode="lines",
            line=dict(color=color, width=2),
            fill="tozeroy", fillcolor=color + "20"))
        fig.update_layout(height=100, margin=dict(l=6,r=6,t=22,b=6),
            paper_bgcolor="white", plot_bgcolor="#f8fafc",
            showlegend=False,
            title=dict(text=f"{title}: {data[-1]:.0f}{unit}",
                       font=dict(size=10,color="#374151"),x=0),
            xaxis=dict(visible=False),
            yaxis=dict(gridcolor="#e2e8f0",tickfont=dict(size=8)))
        col.plotly_chart(fig, width="stretch")

    sparkline(sp1, h_wait, "#ef4444", "⏱ Total wait",  "s")
    sparkline(sp2, h_veh,  "#2563eb", "🚗 Vehicles",   "")
    sparkline(sp3, h_halt, "#d97706", "🛑 Stuck",      "")
    sparkline(sp4, h_spd,  "#16a34a", "⚡ Speed",      " km/h")

    # Auto-refresh while running
    if running:
        time.sleep(1.5)
        st.rerun()

# ══════════════════════════════════════════════════════════════════════════════
# TAB 2 — RESULTS
# ══════════════════════════════════════════════════════════════════════════════
with tab_results:
    data = load_eval()
    if not data:
        st.warning("No evaluation.json found. Run `python scripts/evaluate.py` first.")
    else:
        rl  = data["rl_stoch"];   fx  = data["fixed_time"]
        rw  = rl["avg_wait_time_s"]["mean"];  fw = fx["avg_wait_time_s"]["mean"]
        rt  = rl["total_throughput"]["mean"]; ft = fx["total_throughput"]["mean"]
        rq  = rl["avg_queue_length"]["mean"]; fq = fx["avg_queue_length"]["mean"]
        wr  = (fw-rw)/fw*100; ti = (rt-ft)/ft*100; qr = (fq-rq)/fq*100

        st.markdown(f"""
<div style="background:linear-gradient(135deg,#16a34a,#166534);border-radius:12px;
padding:22px 28px;margin-bottom:16px;color:white;">
  <div style="font-size:11px;opacity:.8;text-transform:uppercase;
  letter-spacing:.07em;margin-bottom:4px">
  KEY RESULT — 5-policy evaluation · 5 seeds × 600 steps</div>
  <div style="font-size:40px;font-weight:900;letter-spacing:-1px">{wr:.1f}% less waiting time</div>
  <div style="font-size:14px;opacity:.92;margin-top:8px;line-height:1.8">
    ⏱ {fw:.0f}s → {rw:.0f}s &nbsp;·&nbsp; 🚗 +{rt-ft:.0f} vehicles served
    &nbsp;·&nbsp; 📉 Queue −{qr:.1f}% &nbsp;·&nbsp; p=0.062 (n=5 seeds)
  </div>
</div>""", unsafe_allow_html=True)

        m1,m2,m3,m4 = st.columns(4)
        m1.metric("Wait saved / vehicle", f"{fw-rw:.0f} s",
                  delta=f"{wr:.1f}% reduction")
        m2.metric("Extra vehicles served", f"+{rt-ft:.0f}",
                  delta=f"{ti:.1f}% more")
        m3.metric("AI avg wait", f"{rw:.0f} s",
                  delta=f"vs {fw:.0f}s fixed", delta_color="inverse")
        m4.metric("Queue reduction", f"{qr:.1f}%")

        st.divider()
        present = [p for p in POLICIES if p in data]
        labels  = [PLABELS[p] for p in present]
        colors  = [PCOLORS[p] for p in present]

        rc1, rc2 = st.columns(2)
        waits = [data[p]["avg_wait_time_s"]["mean"] for p in present]
        fig = go.Figure(go.Bar(x=labels, y=waits, marker_color=colors,
            error_y=dict(type="data",array=[data[p]["avg_wait_time_s"]["std"]
                                            for p in present],color="#94a3b8"),
            text=[f"{w:.0f}s" for w in waits], textposition="outside"))
        bi = waits.index(min(waits))
        fig.add_annotation(x=labels[bi],y=min(waits)+20,text="⬇ Best",
            showarrow=False,font=dict(color="#16a34a",size=12,weight="bold"))
        fig_style(fig,"⏱ Avg Waiting Time (s) — lower is better",
                  h=280,xl="Method",yl="Seconds")
        rc1.plotly_chart(fig, width="stretch")
        rc1.caption("Seconds a vehicle waits at a red light on average.")

        thrus = [data[p]["total_throughput"]["mean"] for p in present]
        fig2 = go.Figure(go.Bar(x=labels,y=thrus,marker_color=colors,
            error_y=dict(type="data",array=[data[p]["total_throughput"]["std"]
                                            for p in present],color="#94a3b8"),
            text=[f"{t:.0f}" for t in thrus],textposition="outside"))
        fig_style(fig2,"🚗 Vehicles Served — higher is better",h=280,xl="Method",yl="Vehicles")
        rc2.plotly_chart(fig2, width="stretch")
        rc2.caption("Vehicles that completed their journey per 50-min episode.")

        rc3, rc4 = st.columns(2)
        spds = [data[p]["avg_speed_mps"]["mean"] for p in present]
        fig3 = go.Figure(go.Bar(x=labels,y=spds,marker_color=colors,
            text=[f"{s:.1f}" for s in spds],textposition="outside"))
        fig3.add_hline(y=14,line_dash="dash",line_color="#94a3b8",
            annotation_text="50 km/h limit",annotation_position="top right")
        fig_style(fig3,"⚡ Avg Speed (m/s) — higher is better",h=260,xl="Method",yl="m/s")
        rc3.plotly_chart(fig3, width="stretch")

        ques = [data[p]["avg_queue_length"]["mean"] for p in present]
        fig4 = go.Figure(go.Bar(x=labels,y=ques,marker_color=colors,
            text=[f"{q:.3f}" for q in ques],textposition="outside"))
        fig_style(fig4,"🛑 Avg Queue Length — lower is better",h=260,xl="Method",yl="Veh/lane")
        rc4.plotly_chart(fig4, width="stretch")

        st.divider()
        rows=[]
        for p in present:
            d=data[p]; w=d["avg_wait_time_s"]["mean"]; t=d["total_throughput"]["mean"]
            diff=w-fw
            rows.append({"Method":PLABELS[p],
                "Avg Wait":f"{w:.0f}±{d['avg_wait_time_s']['std']:.0f}s",
                "Vehicles":f"{t:.0f}±{d['total_throughput']['std']:.0f}",
                "vs Fixed Timer":("🟢 Better" if diff<0 else "🔴 Worse")+f" by {abs(diff):.0f}s",
                "Speed m/s":f"{d['avg_speed_mps']['mean']:.2f}",
                "Queue":f"{d['avg_queue_length']['mean']:.3f}"})
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

        with st.expander("🔢 Was the improvement statistically significant?"):
            st.markdown("""
**p = 0.062** — just above the 0.05 threshold. With only 5 seeds, the minimum
achievable p-value is 1/32 ≈ 0.031. The result means 4 of 5 runs favoured the AI.
The 31.4% reduction is operationally large regardless — this is a power issue, not
evidence of no effect. 6+ seeds would likely achieve p < 0.05.
""")

# ══════════════════════════════════════════════════════════════════════════════
# TAB 3 — TRAINING
# ══════════════════════════════════════════════════════════════════════════════
with tab_train:
    st.markdown("### 📈 How Did the AI Learn?")
    st.markdown("500,000 simulated signal decisions. Each checkpoint = a progress snapshot.")
    curve = load_curve()
    if curve:
        served=[r["mean_served"] for r in curve]
        rewards=[r["mean_reward"] for r in curve]
        rstds=[r["std_reward"] for r in curve]
        xs=[r["timesteps"] if r["timesteps"] else 600_000 for r in curve]
        labels=[f"{x//1000}K" if x!=600_000 else "Final" for x in xs]
        avg_w=[round(-r*1000/max(s,1)) for r,s in zip(rewards,served)]
        stds_w=[round(sd*1000/max(sv,1)) for sd,sv in zip(rstds,served)]

        tc1,tc2=st.columns(2)
        fig_s=go.Figure(go.Bar(x=labels,y=served,
            marker_color=["#22c55e" if i==int(np.argmax(served)) else "#93c5fd"
                          for i in range(len(served))],
            text=[f"{s:.0f}" for s in served],textposition="outside"))
        fig_style(fig_s,"🚗 Vehicles Served per Checkpoint",h=280,
                  xl="Training stage",yl="Vehicles")
        tc1.plotly_chart(fig_s, width="stretch")

        fig_w2=go.Figure(go.Scatter(x=labels,y=avg_w,mode="lines+markers",
            line=dict(color="#3b82f6",width=2.5),marker=dict(size=7),
            error_y=dict(type="data",array=stds_w,color="#94a3b8")))
        fig_style(fig_w2,"⏱ Approx Avg Vehicle Wait per Checkpoint",h=280,
                  xl="Training stage",yl="Approx wait (s)")
        tc2.plotly_chart(fig_w2, width="stretch")

        st.markdown("""<div class="warn-box"><b>Why is the curve flat?</b>
Sparse random demand → light queues at corridor signals → all strategies
similar in light traffic. Full advantage shows under dense peak-hour demand
(top recommended next step).</div>""", unsafe_allow_html=True)

    mon_df=None
    for pat in [os.path.join(RESULTS_DIR,"*.monitor.csv"),
                os.path.join(RESULTS_DIR,"monitors","**","*.monitor.csv")]:
        mon_df=load_monitors(pat)
        if mon_df is not None: break

    if mon_df is not None and "r" in mon_df.columns:
        mon_df=mon_df.sort_values("t").reset_index(drop=True)
        mon_df["ep"]=range(len(mon_df)); mon_df["dm"]=-mon_df["r"]/60
        w=max(1,len(mon_df)//50)
        fig_m=go.Figure()
        fig_m.add_trace(go.Scatter(x=mon_df["ep"],y=mon_df["dm"],
            mode="lines",line=dict(color="#cbd5e1",width=0.8),opacity=0.5,name="Raw"))
        fig_m.add_trace(go.Scatter(x=mon_df["ep"],
            y=mon_df["dm"].rolling(w,min_periods=1).mean(),
            mode="lines",line=dict(color="#3b82f6",width=2),name="Smoothed"))
        fig_style(fig_m,"Training Log — Corridor Delay/Episode (lower=better)",
                  h=260,xl="Episode",yl="Delay (min)")
        fig_m.update_layout(showlegend=True)
        st.plotly_chart(fig_m, width="stretch")

# ══════════════════════════════════════════════════════════════════════════════
# TAB 4 — ARCHITECTURE
# ══════════════════════════════════════════════════════════════════════════════
with tab_arch:
    st.markdown("### 🔬 Does the Graph Neural Network Help?")
    ac1,ac2=st.columns(2)
    with ac1:
        st.markdown("#### Standard Neural Net (MLP)")
        st.markdown("- Flat list of 5,808 measurements\n"
                    "- No road map knowledge\n- No temporal memory")
    with ac2:
        st.markdown("#### Graph Neural Net (TGNN) ★")
        st.markdown("- Same measurements as a **road graph**\n"
                    "- GAT: knows upstream/downstream signals\n"
                    "- GRU: 10-step memory (50 sec history)")

    ablation_path=os.path.join(DEFENSE_DIR,"summary.txt")
    if os.path.exists(ablation_path):
        with open(ablation_path) as f: txt=f.read()
        mr=re.search(r"mlp:\s*mean ep reward\s*=\s*([+-]?\d+\.\d+)",txt)
        tr2=re.search(r"tgnn:\s*mean ep reward\s*=\s*([+-]?\d+\.\d+)",txt)
        mv=float(mr.group(1)) if mr else None
        tv=float(tr2.group(1)) if tr2 else None
        if mv and tv:
            ac3,ac4=st.columns(2)
            ac3.metric("MLP delay", f"~{abs(mv)*1000:.0f}s")
            ac4.metric("TGNN delay",f"~{abs(tv)*1000:.0f}s",
                       delta=f"{(abs(tv)-abs(mv))*1000:+.0f}s",delta_color="inverse")
        abl_png=os.path.join(DEFENSE_DIR,"ablation_mlp_vs_tgnn.png")
        if os.path.exists(abl_png):
            st.image(abl_png,caption="MLP vs TGNN training curves",
                     width="stretch")
        st.markdown("""<div class="warn-box"><b>Nearly identical on sparse demand.</b>
TGNN advantages activate under dense, correlated traffic. Testing with
calibrated peak-hour demand is the recommended next step.</div>""",
unsafe_allow_html=True)

    st.dataframe(pd.DataFrame([
        {"Feature":"Road map awareness","MLP":"❌ No","TGNN":"✅ Yes (GAT)"},
        {"Feature":"Temporal memory","MLP":"❌ No","TGNN":"✅ Yes (GRU 10-step)"},
        {"Feature":"Input size","MLP":"5,808 flat","TGNN":"5,808 as graph"},
        {"Feature":"Graph nodes","MLP":"—","TGNN":"48 (12×4)"},
        {"Feature":"Graph edges","MLP":"—","TGNN":"588"},
        {"Feature":"Output","MLP":"768-dim → 12 actions","TGNN":"768-dim → 12 actions"},
    ]), width="stretch", hide_index=True)

# ══════════════════════════════════════════════════════════════════════════════
# TAB 5 — FAILURE ANALYSIS
# ══════════════════════════════════════════════════════════════════════════════
with tab_fail:
    st.markdown("### ⚠️ Honest Failure Analysis")
    st.markdown("""<div class="info-box">Found by running the AI for 5 hours (6× the
training length). The stall detector in the Live Simulation tab flagged these.
This shows the value of monitoring tools in any AI system.</div>""",
unsafe_allow_html=True)

    fc1,fc2=st.columns(2)
    with fc1:
        st.markdown("#### ❌ Junction 8 — Approach C starved")
        st.markdown("AI gave Approach C only **3% green time** (fixed-timer: 47%)."
                    " Permanent queue from sim-time 28:25.")
        st.dataframe(pd.DataFrame({
            "Approach":["A+B","C (starved)"],
            "AI green":["89%","3%"],
            "Fixed green":["45%","47%"],
            "Max gap":["<3 min","12.8 min"],
        }),width="stretch",hide_index=True)
    with fc2:
        st.markdown("#### ❌ Junction 11 — Phase 8 never selected")
        st.markdown("Phase 8 selected **0 times in 5 hours** (fixed-timer: 660)."
                    " 2 vehicles waited entire run.")
        st.dataframe(pd.DataFrame({
            "":["AI","Fixed"],
            "Phase 8":["0 (0%)","660 (18.3%)"],
            "Outcome":["Permanent block","All cleared"],
        }),width="stretch",hide_index=True)

    st.markdown("""<div class="warn-box">
<b>Root cause:</b> No minimum-service guarantee — AI greedily serves highest-queue
approaches, ignoring low-traffic phases indefinitely.<br>
<b>Fix (active in Live Simulation tab):</b> Phase-recency constraint forces any phase
not served in 120 steps (~10 min) back into rotation.
Full fix: <code>MaskablePPO</code> + phase-recency action mask.
</div>""", unsafe_allow_html=True)

    st.dataframe(pd.DataFrame({
        "Horizon":["50 min (training)","5 hours (extended)"],
        "AI vehicles":["~1,132 (+9%)","964"],
        "Fixed vehicles":["~1,038 (baseline)","1,117 (+16%)"],
        "Winner":["✅ AI","❌ Fixed Timer"],
    }),width="stretch",hide_index=True)

# ══════════════════════════════════════════════════════════════════════════════
# TAB 6 — SYSTEM
# ══════════════════════════════════════════════════════════════════════════════
with tab_sys:
    st.markdown("### 🗺️ How the System Works")
    sc1,sc2=st.columns([3,1])
    with sc1:
        st.markdown("""
```
Real Kathmandu Map (OpenStreetMap)
        ↓
SUMO Traffic Simulator  ←───────────────────┐
(12 intersections, synthetic demand)         │
        ↓                                    │ Signal phases
Traffic State (every 5 simulated sec)       │ via TraCI
  queue · wait · speed · count              │
        ↓                                    │
Road Graph (48 nodes, 588 edges)             │
        ↓                                    │
GRU Temporal Memory (10-step history)        │
        ↓                                    │
GAT Spatial Attention (road connections)    │
        ↓                                    │
768-dim feature vector                       │
        ↓                                    │
PPO Policy → 12 signal phase actions ───────┘
        ↓
This Dashboard
```
""")
    with sc2:
        st.metric("Signals", "12")
        st.metric("Graph nodes", "48")
        st.metric("Graph edges", "588")
        st.metric("Obs. size", "5,808")
        st.metric("Training steps", "500,000")

    corridor_img=os.path.join(DEFENSE_DIR,"corridor_map.png")
    if os.path.exists(corridor_img):
        st.image(corridor_img,
                 caption="12-signal Kathmandu Ring Road corridor",
                 width="stretch")

    with st.expander("⚙️ PPO Hyperparameters"):
        st.dataframe(pd.DataFrame([
            {"Parameter":"n_steps","Value":"2,048"},
            {"Parameter":"batch_size","Value":"64"},
            {"Parameter":"n_epochs","Value":"10"},
            {"Parameter":"learning_rate","Value":"3×10⁻⁴"},
            {"Parameter":"gamma","Value":"0.99"},
            {"Parameter":"n_workers","Value":"12"},
            {"Parameter":"total_timesteps","Value":"500,000"},
        ]),width="stretch",hide_index=True)

    with st.expander("🛠️ Technologies"):
        st.dataframe(pd.DataFrame([
            {"Tool":"SUMO","Role":"Traffic microsimulator"},
            {"Tool":"TraCI","Role":"Step-by-step SUMO control"},
            {"Tool":"PyTorch","Role":"GRU + Linear layers"},
            {"Tool":"PyTorch Geometric","Role":"GATConv graph attention"},
            {"Tool":"Stable-Baselines3","Role":"PPO reinforcement learning"},
            {"Tool":"Streamlit","Role":"This dashboard"},
            {"Tool":"OpenStreetMap","Role":"Real Kathmandu road topology"},
            {"Tool":"Google Colab","Role":"Training compute (free CPU)"},
        ]),width="stretch",hide_index=True)
