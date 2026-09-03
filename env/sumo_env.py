import json
import os
import sys
import time
from collections import defaultdict, deque

import gymnasium as gym
import numpy as np
import traci
from traci import constants as _C
import sumolib

SUMO_HOME = os.environ.get("SUMO_HOME", "")
if not SUMO_HOME:
    try:
        import eclipse_sumo
        SUMO_HOME = eclipse_sumo.SUMO_HOME
    except ImportError:
        SUMO_HOME = os.path.join(os.path.dirname(traci.__file__), os.pardir)
    SUMO_HOME = os.path.abspath(SUMO_HOME)
    os.environ["SUMO_HOME"] = SUMO_HOME

_DATA = os.path.join(os.path.dirname(__file__), "../data")
# Prefer the TLS-augmented network (extra signals added at real chowks that OSM
# leaves unsignalised — see scripts/patch_net_tls.py) when it is present.
_NET_PLAIN = os.path.join(_DATA, "kathmandu.net.xml")
_NET_TLS = os.path.join(_DATA, "kathmandu_tls.net.xml")
NET_FILE = _NET_TLS if os.path.exists(_NET_TLS) else _NET_PLAIN
ROUTE_FILE = os.path.join(_DATA, "kathmandu.rou.xml")
CONFIG_FILE = os.path.join(_DATA, "kathmandu.sumocfg")

# Small corridor-only network (Tinkune -> Tripureshwor), rebuilt from OSM with
# --junctions.join-dist 3 / --tls.join false so the chowks are NOT fused into
# 8-12-phase mega-junctions the way the full city net does. Used ONLY by the
# live demo (scripts/demo_web.py); the RL/eval path keeps NET_FILE untouched.
_NET_CORRIDOR = os.path.join(_DATA, "kathmandu_corridor.net.xml")
DEMO_NET_FILE = _NET_CORRIDOR if os.path.exists(_NET_CORRIDOR) else NET_FILE

# Legacy set (scattered across the city; NOT road-connected -> no spatial
# message passing). Kept for back-compat / ablation only.
CITY_TLS = [
    'cluster_10220974258_10220974259_10961297108',  # Lal Darbar Marg / Kamal Pokhari
    'cluster_10687893234_8901278187',                # Tripureshwor
    'cluster_10870291012_3488685390',                # Kumari Marg / Tripureshwor
    'cluster_10877670844_10960928355_10960928356',   # Uttar Dhoka / Durbar Square area
    'cluster_11762568850_2516770472',                # Sinamangal (airport area)
    'cluster_1791496023_2169463880',                 # Nirwachan Chowk / Lokanthali (Bhaktapur)
    'cluster_1791496040_2169477231',                 # Lokanthali (Bhaktapur)
    'cluster_1835496556_2334339664_3489002112',      # Mitra Marg (Lalitpur)
    'cluster_1835496746_6695085533',                 # Buddhanagar
    'cluster_1835496817_3493974276_6441599049',      # Ganga Devi Marg / Buddhanagar
]

# Legacy 12-signal RL corridor (single connected component, ~2.2 x 0.76 km near
# Koteshwor). Kept as a stable list so scripts that load the pre-existing PPO/TGNN
# checkpoints (evaluate.py, the training harnesses) still import something with the
# 12-signal / 5808-dim observation shape those checkpoints expect.
LEGACY_CORRIDOR_TLS = [
    '1825190201',
    '2168884088',
    '2168897190',
    '3486910243',
    '360715515',
    '6989026426',
    '7653770767',
    'cluster_10979986426_8651544309',
    'cluster_2168884076_360715521_5310844689',
    'cluster_2177065942_2177065949',
    'cluster_2177065994_2177065996',
    'cluster_3499457560_9078305977',
]

# Primary control set: the Tinkune -> Tripureshwor demo corridor, resolved from
# data/corridor.json (written by scripts/build_corridor.py). Falls back to the
# legacy 12-signal set if that file is missing.
CORRIDOR_JSON = os.path.join(os.path.dirname(__file__), "../data/corridor.json")


def load_corridor_junctions():
    """Return the parsed junction list from data/corridor.json (or [])."""
    try:
        with open(CORRIDOR_JSON, encoding="utf-8") as f:
            return json.load(f).get("junctions", [])
    except (OSError, ValueError):
        return []


_corridor = load_corridor_junctions()
CORRIDOR_TLS = [j["tls_id"] for j in _corridor] or list(LEGACY_CORRIDOR_TLS)

DELTA_TIME = 5      # seconds per action step
MIN_GREEN = 10      # minimum green time in seconds
MAX_STEPS = 600     # 3000 sim-s; keeps episodes non-empty per Stage 0 diag (4 seeds)
MAX_STARVATION_TIME = 600  # AI Safety: Max simulated seconds a phase can be ignored

# --- TGNN observation layout ----------------------------------------------
# Each lane-group node carries LANE_FEATS per-lane quantities plus PHASE_FEATS
# TLS-level quantities (repeated per node). A HISTORY_STEPS-long rolling buffer
# is flattened into the observation so the (stateless) SB3 policy sees temporal
# context; the per-TLS green-phase validity mask is appended at the tail.
HISTORY_STEPS = 10
LANE_FEATS = 6       # queue, wait, count, speed, occupancy, freespeed_ratio
PHASE_FEATS = 6      # phase one-hot (4) + elapsed_green + is_green
FEATS_PER_NODE = LANE_FEATS + PHASE_FEATS
N_PHASES = 4

_QUEUE_MAX, _WAIT_MAX, _COUNT_MAX, _SPEED_MAX, _ELAPSED_MAX = 50.0, 300.0, 100.0, 14.0, 120.0

_LANE_SUB_VARS = [
    _C.LAST_STEP_VEHICLE_HALTING_NUMBER,
    _C.VAR_WAITING_TIME,
    _C.LAST_STEP_VEHICLE_NUMBER,
    _C.LAST_STEP_MEAN_SPEED,
]


class KathmanduTrafficEnv(gym.Env):
    metadata = {"render_modes": ["human"]}

    def __init__(self, tls_ids=None, render_mode=None, use_gui=False, port=8813,
                 max_steps=None, window_size="1440,900", window_pos="60,40"):
        super().__init__()
        self.use_gui = use_gui
        self.render_mode = render_mode
        self.port = port
        self.max_steps = max_steps or MAX_STEPS
        self.window_size = window_size
        self.window_pos = window_pos

        # Load network to get traffic light info
        net = sumolib.net.readNet(NET_FILE)
        # Use the connected corridor by default
        self.tls_ids = list(tls_ids) if tls_ids else list(CORRIDOR_TLS)
        self.n_tls = len(self.tls_ids)
        self.n_phases = N_PHASES
        self.lanes_per_tls = 4
        self.n_nodes = self.n_tls * self.lanes_per_tls

        hist_size = HISTORY_STEPS * self.n_nodes * FEATS_PER_NODE
        mask_size = self.n_tls * self.n_phases
        self.observation_space = gym.spaces.Box(
            low=0.0, high=1.0, shape=(hist_size + mask_size,), dtype=np.float32
        )
        # Action: phase index for each TLS (invalid yellow/all-red phases are
        # masked out in step() via the green-phase guard).
        self.action_space = gym.spaces.MultiDiscrete([self.n_phases] * self.n_tls)

        self.step_count = 0
        self.current_phase_duration = {tls: 0 for tls in self.tls_ids}
        # Bug 5: keyed by the real green-phase indices, which run past n_phases-1
        # for multi-phase junctions (New Baneshwor: 0..11) — a fixed range(4) dict
        # KeyErrors in step() and action_masks(). defaultdict(float) returns 0.0
        # for any phase index, same as the old seed for 0..3.
        self.time_since_last_green = {tls: defaultdict(float) for tls in self.tls_ids}
        self._green_phases = {}
        self._history = deque(maxlen=HISTORY_STEPS)

    def _subscribe(self):
        self._lanes_by_tls = {}
        self._obs_lanes = {}
        for tls_id in self.tls_ids:
            if tls_id in traci.trafficlight.getIDList():
                lanes = list(dict.fromkeys(traci.trafficlight.getControlledLanes(tls_id)))
                self._lanes_by_tls[tls_id] = lanes
                self._obs_lanes[tls_id] = lanes[:self.lanes_per_tls]
                prog = traci.trafficlight.getAllProgramLogics(tls_id)[0]
                self._green_phases[tls_id] = {
                    i for i, p in enumerate(prog.phases)
                    if any(c in "gG" for c in getattr(p, "state", ""))
                }
        for lanes in self._lanes_by_tls.values():
            for lane in lanes:
                traci.lane.subscribe(lane, _LANE_SUB_VARS)
        for tls_id in self._lanes_by_tls:
            traci.trafficlight.subscribe(tls_id, [_C.TL_CURRENT_PHASE])
        self._phase = {
            tls_id: traci.trafficlight.getPhase(tls_id)
            for tls_id in self._lanes_by_tls
        }

    def reset(self, seed=None, options=None):
        super().reset(seed=seed)
        try:
            if traci.isLoaded():
                traci.close()
        except:
            pass
        # Small delay to let port free
        time.sleep(0.5)

        binary = "sumo-gui" if self.use_gui else "sumo"
        sumo_cmd = [
            binary,
            "--net-file", NET_FILE,
            "--start",  # auto-start GUI sim, else TraCI steps hang on paused GUI
            "--route-files", ROUTE_FILE,
            "--begin", "0",
            "--end", "100000",
            "--step-length", "1",
            "--ignore-route-errors", "true",
            "--time-to-teleport", "-1",
            "--waiting-time-memory", "1000",
            "--no-step-log",
            "--no-warnings", "true",
            "--seed", str(seed or 42),
        ]
        if self.use_gui and self.window_size:
            sumo_cmd += ["--window-size", self.window_size]
        if self.use_gui and self.window_pos:
            sumo_cmd += ["--window-pos", self.window_pos]
        traci.start(sumo_cmd, port=self.port)
        self._subscribe()
        self.step_count = 0
        self.current_phase_duration = {tls: 0 for tls in self.tls_ids}
        # Bug 5: keyed by the real green-phase indices, which run past n_phases-1
        # for multi-phase junctions (New Baneshwor: 0..11) — a fixed range(4) dict
        # KeyErrors in step() and action_masks(). defaultdict(float) returns 0.0
        # for any phase index, same as the old seed for 0..3.
        self.time_since_last_green = {tls: defaultdict(float) for tls in self.tls_ids}

        frame = self._get_frame()
        self._history.clear()
        for _ in range(HISTORY_STEPS):
            self._history.append(frame)
        return self._get_obs(), {}

    def step(self, action):
        # Handle both (n_tls,) and (1, n_tls) action shapes from VecEnv
        if isinstance(action, np.ndarray) and action.ndim == 2:
            action = action[0]  # Remove batch dimension

        # Apply phase actions (enforce min green AND only allow green phases)
        for i, tls_id in enumerate(self.tls_ids):
            if tls_id not in self._lanes_by_tls:
                continue
            desired_phase = int(action[i])
            green = self._green_phases.get(tls_id, set(range(self.n_phases)))
            sub = traci.trafficlight.getSubscriptionResults(tls_id)
            current_phase = int(sub.get(_C.TL_CURRENT_PHASE, self._phase[tls_id]))
            duration = self.current_phase_duration[tls_id]

            if (desired_phase in green and desired_phase != current_phase
                    and duration >= MIN_GREEN):
                traci.trafficlight.setPhase(tls_id, desired_phase)
                self._phase[tls_id] = desired_phase
                self.current_phase_duration[tls_id] = 0
            else:
                # invalid phase (yellow/all-red) or min-green not met: stay put
                self.current_phase_duration[tls_id] += DELTA_TIME
            
            # AI Safety: Update time since last green for all green phases
            for p in green:
                if p == self._phase[tls_id]:
                    self.time_since_last_green[tls_id][p] = 0.0
                else:
                    self.time_since_last_green[tls_id][p] += DELTA_TIME

        # Advance simulation
        for _ in range(DELTA_TIME):
            traci.simulationStep()
        self.step_count += 1
        self._history.append(self._get_frame())

        obs = self._get_obs()
        reward = self._get_reward()
        terminated = self.step_count >= self.max_steps
        truncated = False
        info = {"step": self.step_count, "reward": reward}
        return obs, reward, terminated, truncated, info

    def _get_frame(self):
        """One observation frame: N * FEATS_PER_NODE floats.

        Per lane-group node: [queue, wait, count, speed, occupancy,
        freespeed_ratio] (per lane) + [phase one-hot (4), elapsed_green,
        is_green] (per TLS, repeated across the TLS's nodes).
        """
        obs = []
        for tls_id in self.tls_ids:
            phase = self._phase.get(tls_id, 0)
            elapsed = min(self.current_phase_duration[tls_id] / _ELAPSED_MAX, 1.0)
            green = self._green_phases.get(tls_id, set())
            is_green = 1.0 if phase in green else 0.0
            ph = np.zeros(self.n_phases, dtype=np.float32)
            if 0 <= phase < self.n_phases:
                ph[phase] = 1.0

            lane_feats = []
            for lane in self._obs_lanes.get(tls_id, []):
                speed_raw = traci.lane.getLastStepMeanSpeed(lane)
                max_speed = traci.lane.getMaxSpeed(lane)
                freespeed_ratio = min(speed_raw / max_speed, 1.0) if max_speed > 0 else 0.0
                lane_feats.extend([
                    min(traci.lane.getLastStepHaltingNumber(lane) / _QUEUE_MAX, 1.0),
                    min(traci.lane.getWaitingTime(lane) / _WAIT_MAX, 1.0),
                    min(traci.lane.getLastStepVehicleNumber(lane) / _COUNT_MAX, 1.0),
                    min(speed_raw / _SPEED_MAX, 1.0),
                    min(traci.lane.getLastStepOccupancy(lane), 1.0),
                    freespeed_ratio,
                ])
            while len(lane_feats) < self.lanes_per_tls * LANE_FEATS:
                lane_feats.extend([0.0] * LANE_FEATS)

            for k in range(self.lanes_per_tls):
                obs.extend(lane_feats[k * LANE_FEATS:(k + 1) * LANE_FEATS])
                obs.extend(ph)
                obs.append(elapsed)
                obs.append(is_green)

        return np.asarray(obs, dtype=np.float32)

    def _get_obs(self):
        """History buffer (T x N x F) flattened, plus the green-phase mask."""
        hist = np.concatenate([np.asarray(f, dtype=np.float32) for f in self._history])
        mask = np.zeros(self.n_tls * self.n_phases, dtype=np.float32)
        for i, tls_id in enumerate(self.tls_ids):
            green = self._green_phases.get(tls_id, set())
            for p in range(self.n_phases):
                mask[i * self.n_phases + p] = 1.0 if p in green else 0.0
        return np.concatenate([hist, mask])

    # Kept for back-compat with legacy callers.
    def _get_obs_direct(self):
        return self._get_frame()

    def _get_reward(self):
        """Composite reward that avoids the flat-learning-curve problem.

        Components (all normalised to a similar scale):
          - Wait penalty  : -sum(waiting_time) / 1000          (dominant signal)
          - Queue penalty : -sum(halting_vehicles) / 100        (local congestion)
          - Throughput    : +arrived_vehicles * 0.5             (episode-wide goal)
          - Speed bonus   : +mean_speed_fraction * 0.2          (smooth flow)

        The arrived-vehicle count uses traci.simulation.getArrivedNumber() which
        returns the PER-STEP count; it is already a positive incentive to clear
        vehicles rather than merely hold them at red.

        Compared to the original -wait/1000 only reward, this gives the policy:
          1. A denser positive signal when vehicles clear intersections.
          2. A queue penalty that fires even in very sparse demand (where waiting
             time can be zero while queues are non-zero due to short lane segments).
        """
        total_wait = 0.0
        total_queue = 0.0
        total_speed = 0.0
        speed_count = 0

        for tls_id in self._lanes_by_tls:
            seen = set()
            for lane in self._lanes_by_tls[tls_id]:
                if lane in seen:
                    continue
                seen.add(lane)
                r = traci.lane.getSubscriptionResults(lane) or {}
                total_wait  += r.get(_C.VAR_WAITING_TIME, 0.0)
                total_queue += r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)
                s = r.get(_C.LAST_STEP_MEAN_SPEED, -1.0)
                if s >= 0.0:
                    max_s = traci.lane.getMaxSpeed(lane) or _SPEED_MAX
                    total_speed += s / max_s
                    speed_count += 1

        arrived  = traci.simulation.getArrivedNumber()
        speed_frac = total_speed / speed_count if speed_count else 0.0

        reward = (
            -total_wait  / 1000.0          # wait penalty   (dominant)
            - total_queue / 100.0           # queue penalty  (sparse-demand helper)
            + arrived    * 0.5              # throughput bonus
            + speed_frac * 0.2             # smooth-flow bonus
        )
        return float(reward)

    def action_masks(self) -> np.ndarray:
        """Return a flat boolean mask of valid actions for use with MaskablePPO.

        Shape: (n_tls * n_phases,) — True where the phase is a valid green phase.
        AI Safety: Forces selection of any phase that has been starved beyond MAX_STARVATION_TIME.
        """
        mask = np.zeros(self.n_tls * self.n_phases, dtype=bool)
        for i, tls_id in enumerate(self.tls_ids):
            green = self._green_phases.get(tls_id, set(range(self.n_phases)))
            
            # Check for starvation
            starved_phases = [p for p in green if self.time_since_last_green[tls_id][p] >= MAX_STARVATION_TIME]
            
            if starved_phases:
                # AI Safety Override: Mask out all non-starved phases
                for p in starved_phases:
                    mask[i * self.n_phases + p] = True
            else:
                # Normal operation: all green phases are valid
                for p in green:
                    mask[i * self.n_phases + p] = True
        return mask

    def close(self):
        if traci.isLoaded():
            traci.close()
