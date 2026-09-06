"""
Headless render of the trained TGNN+PPO policy (rl_stoch) on the Kathmandu
12-signal corridor at light demand -> ~5-minute MP4.

Honest labelling: this runs results/defense/models_tgnn/ppo_kathmandu_parallel_final.zip
(the actual trained model) with stochastic action sampling, on the LEGACY 12-signal
corridor and the plain training net. Light demand (--scale) so the corridor mostly
free-flows, which is the model's best-case operating point (within its 600-step /
~50-min training horizon).

Overlay shows, per junction: current phase colour (green/amber/red), queue length,
and elapsed green -- so "green responds to vehicle count" and "neighbouring
junctions are controlled together" are visible where they are real.
"""
import os
import shutil
import subprocess
import sys
from collections import defaultdict, deque

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection

ROOT = "/Users/pukarchalise/Projects/smart-traffic-kathmandu"
SCRATCH = os.path.dirname(os.path.abspath(__file__))
FRAMES = os.path.join(SCRATCH, "frames")
OUT_MP4 = os.path.join(ROOT, "FYP_DEMO_TGNN_model_corridor.mp4")
MODEL = os.path.join(ROOT, "results/defense/models_tgnn/ppo_kathmandu_parallel_final.zip")

sys.path.insert(0, ROOT)
import env.sumo_env as se
se.NET_FILE = se._NET_PLAIN                       # match the training net
from env.sumo_env import (KathmanduTrafficEnv, LEGACY_CORRIDOR_TLS, DELTA_TIME,
                          HISTORY_STEPS)
from models.tgnn_extractor import TGNFeatureExtractor  # noqa: F401 (unpickle)
from stable_baselines3 import PPO
import traci

N_STEPS = int(os.environ.get("N_STEPS", "600"))   # 600 x 5 s = 3000 sim-s ~= 50 min
SUBSTEPS = DELTA_TIME    # render after each internal simulationStep -> 3000 frames
FPS = 10                 # 3000 / 10 = 300 s = 5 min
SCALE = float(os.environ.get("SCALE", "1.35"))    # SUMO --scale: moderate load so
                                                  # queues form & clear (model keeps flow)
SEED = 7


class RenderEnv(KathmanduTrafficEnv):
    """KathmanduTrafficEnv + --scale + a per-simulation-step render hook,
    and a KeyError guard for junctions whose green phases go past index 3."""

    def reset(self, seed=None, options=None):
        import time as _t
        try:
            if traci.isLoaded():
                traci.close()
        except Exception:
            pass
        _t.sleep(0.5)
        cmd = [
            "sumo", "--net-file", se.NET_FILE, "--start",
            "--route-files", se.ROUTE_FILE, "--begin", "0", "--end", "100000",
            "--step-length", "1", "--scale", str(SCALE),
            "--ignore-route-errors", "true", "--time-to-teleport", "-1",
            "--waiting-time-memory", "1000", "--no-step-log", "--no-warnings", "true",
            "--seed", str(seed or 42),
        ]
        traci.start(cmd, port=self.port)
        self._subscribe()
        self.step_count = 0
        self.current_phase_duration = {t: 0 for t in self.tls_ids}
        self.time_since_last_green = {t: defaultdict(float) for t in self.tls_ids}
        frame = self._get_frame()
        self._history = deque(maxlen=HISTORY_STEPS)
        for _ in range(HISTORY_STEPS):
            self._history.append(frame)
        return self._get_obs(), {}

    def step_render(self, action, render_cb):
        if isinstance(action, np.ndarray) and action.ndim == 2:
            action = action[0]
        for i, tls_id in enumerate(self.tls_ids):
            if tls_id not in self._lanes_by_tls:
                continue
            desired = int(action[i])
            green = self._green_phases.get(tls_id, set(range(self.n_phases)))
            sub = traci.trafficlight.getSubscriptionResults(tls_id) or {}
            from traci import constants as _C
            cur = int(sub.get(_C.TL_CURRENT_PHASE, self._phase[tls_id]))
            dur = self.current_phase_duration[tls_id]
            if desired in green and desired != cur and dur >= se.MIN_GREEN:
                traci.trafficlight.setPhase(tls_id, desired)
                self._phase[tls_id] = desired
                self.current_phase_duration[tls_id] = 0
            else:
                self.current_phase_duration[tls_id] += DELTA_TIME
            for p in green:
                self.time_since_last_green[tls_id][p] = (
                    0.0 if p == self._phase[tls_id]
                    else self.time_since_last_green[tls_id][p] + DELTA_TIME)
        for _ in range(SUBSTEPS):
            traci.simulationStep()
            render_cb()
        self.step_count += 1
        self._history.append(self._get_frame())
        return self._get_obs()


def main():
    if os.path.isdir(FRAMES):
        shutil.rmtree(FRAMES)
    os.makedirs(FRAMES)

    print("loading model ...", flush=True)
    model = PPO.load(MODEL, device="cpu")
    env = RenderEnv(tls_ids=list(LEGACY_CORRIDOR_TLS), port=8232)
    obs, _ = env.reset(seed=SEED)

    tls_ids = env.tls_ids
    # junction positions (junction id == tls id for these corridor clusters)
    jpos = {}
    for t in tls_ids:
        try:
            jpos[t] = traci.junction.getPosition(t)
        except traci.TraCIException:
            jpos[t] = None
    xs = [p[0] for p in jpos.values() if p]
    ys = [p[1] for p in jpos.values() if p]
    cx, cy = np.mean(xs), np.mean(ys)
    pad = 170.0
    x0, x1 = min(xs) - pad, max(xs) + pad
    y0, y1 = min(ys) - pad, max(ys) + pad

    # static road polylines within the view box (from sumolib)
    net = se.sumolib.net.readNet(se.NET_FILE)
    segs = []
    for e in net.getEdges():
        if e.isSpecial():
            continue
        shp = e.getShape()
        for a, b in zip(shp[:-1], shp[1:]):
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            if x0 - 60 <= mx <= x1 + 60 and y0 - 60 <= my <= y1 + 60:
                segs.append([a, b])
    print(f"{len(segs)} road segments in view", flush=True)

    # controlled lanes per junction (for queue readout)
    ctrl = {t: list(dict.fromkeys(traci.trafficlight.getControlledLanes(t)))
            for t in tls_ids}

    # ---- sustained light injection so the corridor stays populated for 5 min ----
    # (the base route file front-loads all trips into the first ~600 s)
    in_edges = {t: sorted({ln.rsplit("_", 1)[0] for ln in ctrl[t]}) for t in tls_ids}
    route_pool = []
    for a in range(len(tls_ids)):
        for b in range(len(tls_ids)):
            if a == b:
                continue
            for ea in in_edges[tls_ids[a]][:2]:
                for eb in in_edges[tls_ids[b]][:2]:
                    try:
                        r = traci.simulation.findRoute(ea, eb)
                        if r and len(r.edges) >= 3:
                            route_pool.append(r.edges)
                    except traci.TraCIException:
                        pass
    # de-dup, keep a manageable pool
    seen = set(); uniq = []
    for e in route_pool:
        k = (e[0], e[-1], len(e))
        if k not in seen:
            seen.add(k); uniq.append(e)
    route_pool = uniq[:60]
    print(f"{len(route_pool)} injection routes", flush=True)
    for i, e in enumerate(route_pool):
        traci.route.add(f"inj{i}", e)
    _rng = np.random.default_rng(SEED)
    _inj = {"n": 0}
    INJ_PER_STEP = int(os.environ.get("INJ", "5"))
    INJ_MAX_ALIVE = 240

    def inject():
        if not route_pool:
            return
        alive = sum(1 for v in traci.vehicle.getIDList() if v.startswith("inj"))
        if alive >= INJ_MAX_ALIVE:
            return
        for _ in range(INJ_PER_STEP):
            rid = f"inj{int(_rng.integers(len(route_pool)))}"
            vid = f"inj{_inj['n']}"; _inj["n"] += 1
            try:
                traci.vehicle.add(vid, rid, departLane="free", departSpeed="max")
            except traci.TraCIException:
                pass

    GREEN, AMBER, RED, IDLE = "#39d353", "#e3b341", "#f85149", "#8b949e"
    QMAX = 18  # queue bar full-scale

    # ---- figure: left = corridor map, right = per-junction queue panel ----
    fig = plt.figure(figsize=(13.6, 8.0), dpi=92)
    fig.patch.set_facecolor("#0f1216")
    gs = fig.add_gridspec(1, 2, width_ratios=[2.55, 1.0], wspace=0.04,
                          left=0.015, right=0.985, top=0.90, bottom=0.045)
    ax = fig.add_subplot(gs[0, 0])
    axq = fig.add_subplot(gs[0, 1])
    for a in (ax, axq):
        a.set_facecolor("#0f1216")
        for s in a.spines.values():
            s.set_visible(False)

    ax.add_collection(LineCollection(segs, colors="#2b323b", linewidths=0.7, zorder=1))
    ax.set_xlim(x0, x1); ax.set_ylim(y0, y1); ax.set_aspect("equal")
    ax.set_xticks([]); ax.set_yticks([])

    veh_scat = ax.scatter([], [], s=17, c=[], cmap="RdYlGn", vmin=0, vmax=13,
                          zorder=3, linewidths=0, alpha=0.95)
    jdots = ax.scatter([jpos[t][0] for t in tls_ids], [jpos[t][1] for t in tls_ids],
                       s=[230] * len(tls_ids), c=[IDLE] * len(tls_ids),
                       edgecolors="white", linewidths=1.5, zorder=5)
    for i, t in enumerate(tls_ids):
        ax.text(jpos[t][0], jpos[t][1] - 46, f"J{i+1}", color="#c9d4df",
                fontsize=7.5, ha="center", va="top", zorder=6, family="monospace")

    # right panel: horizontal queue bars, one row per junction (J1 top .. J12 bottom)
    yrows = np.arange(len(tls_ids))[::-1]
    qbars = axq.barh(yrows, [0] * len(tls_ids), height=0.62, color=IDLE, zorder=3)
    axq.set_xlim(0, QMAX); axq.set_ylim(-0.7, len(tls_ids) - 0.3)
    axq.set_yticks(yrows)
    axq.set_yticklabels([f"J{i+1}" for i in range(len(tls_ids))],
                        color="#c9d4df", fontsize=8, family="monospace")
    axq.set_xticks([0, 6, 12, 18])
    axq.tick_params(colors="#5c6773", labelsize=7)
    axq.set_title("queue (halting vehicles)  →  green time follows queue",
                  color="#9fb3c8", fontsize=8.5, pad=8, family="monospace")
    axq.grid(axis="x", color="#20262e", linewidth=0.6)
    qtext = [axq.text(QMAX - 0.3, y, "", color="white", fontsize=7,
                      ha="right", va="center", family="monospace", zorder=5)
             for y in yrows]

    title = fig.text(0.015, 0.965, "", color="white", fontsize=13.5, va="top",
                     family="monospace")
    sub = fig.text(0.015, 0.925, "", color="#9fb3c8", fontsize=9.5, va="top",
                   family="monospace")
    fig.text(0.985, 0.012,
             "Trained TGNN+PPO policy (rl_stoch, stochastic)   ·   real Kathmandu "
             "12-signal corridor (OSM)   ·   SUMO   ·   dots = vehicles coloured by speed",
             color="#6b7c8f", fontsize=7.6, ha="right", va="bottom")

    frame_idx = [0]
    stats = {"served": 0}

    def phase_color(t):
        try:
            st = traci.trafficlight.getRedYellowGreenState(t)
        except traci.TraCIException:
            return IDLE
        if "G" in st or "g" in st:
            return GREEN
        if "y" in st or "Y" in st:
            return AMBER
        if "r" in st or "R" in st:
            return RED
        return IDLE

    def render():
        i = frame_idx[0]
        frame_idx[0] += 1
        vids = traci.vehicle.getIDList()
        if vids:
            pos = np.array([traci.vehicle.getPosition(v) for v in vids])
            spd = np.array([traci.vehicle.getSpeed(v) for v in vids])
            m = ((pos[:, 0] >= x0) & (pos[:, 0] <= x1)
                 & (pos[:, 1] >= y0) & (pos[:, 1] <= y1))
            veh_scat.set_offsets(pos[m] if m.any() else np.empty((0, 2)))
            veh_scat.set_array(spd[m] if m.any() else np.array([]))
        else:
            veh_scat.set_offsets(np.empty((0, 2)))
            veh_scat.set_array(np.array([]))

        cols, sizes = [], []
        for j, t in enumerate(tls_ids):
            q = 0
            for ln in ctrl[t]:
                try:
                    q += traci.lane.getLastStepHaltingNumber(ln)
                except traci.TraCIException:
                    pass
            c = phase_color(t)
            cols.append(c)
            sizes.append(150 + 24 * min(q, QMAX))
            eg = int(env.current_phase_duration.get(t, 0))
            qbars[j].set_width(min(q, QMAX))
            qbars[j].set_color(c)
            qtext[j].set_text(f"q{q:<2} {eg:>3}s")
        jdots.set_color(cols)
        jdots.set_sizes(sizes)

        stats["served"] += traci.simulation.getArrivedNumber()
        simt = int(traci.simulation.getTime())
        n_here = len(np.asarray(veh_scat.get_offsets()))
        title.set_text(f"Kathmandu adaptive corridor   t = {simt // 60:02d}:{simt % 60:02d} sim"
                       f"    step {env.step_count}/{N_STEPS}")
        sub.set_text(f"vehicles shown: {n_here:>3}   trips completed: {stats['served']:>4}   "
                     f"serving green: {cols.count(GREEN):>2}/{len(tls_ids)}   demand x{SCALE:g}")
        fig.savefig(os.path.join(FRAMES, f"f{i:05d}.png"),
                    facecolor=fig.get_facecolor())

    print("rendering ...", flush=True)
    for k in range(N_STEPS):
        inject()
        act = model.predict(obs, deterministic=False)[0]
        obs = env.step_render(act, render)
        if k % 25 == 0:
            alive = sum(1 for v in traci.vehicle.getIDList() if v.startswith("inj"))
            print(f"  step {k}/{N_STEPS}  frames={frame_idx[0]}  inj_alive={alive}",
                  flush=True)
    traci.close()
    plt.close(fig)

    print(f"{frame_idx[0]} frames -> encoding {OUT_MP4}", flush=True)
    subprocess.run([
        "ffmpeg", "-y", "-framerate", str(FPS), "-i",
        os.path.join(FRAMES, "f%05d.png"),
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23",
        "-movflags", "+faststart", OUT_MP4,
    ], check=True)
    sz = os.path.getsize(OUT_MP4) / 1e6
    print(f"done: {OUT_MP4}  ({sz:.1f} MB, ~{frame_idx[0]/FPS:.0f}s)")


if __name__ == "__main__":
    main()
