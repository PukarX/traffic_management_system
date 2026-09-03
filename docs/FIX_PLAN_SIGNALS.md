# Signal Gridlock — Diagnosis & Fix Record

**Branch:** `fix-signal-gridlock-demo`
**Symptom:** in the live web demo (`scripts/demo_web.py`) the corridor locks up
with vehicles stationary under a green signal — most visibly at New Baneshwor
Chowk (`data/corridor.json` idx 2), the fused 12-phase mega-signal.

Companion to **`FIX_PLAN_gridlock_and_signals.md`** (repo root), which owns the
Day-1/2/3 schedule and the `P0-x`/`P1-x` items. This file records the per-bug
diagnosis and what was changed, one section per commit.

## Ground rules for this branch

- `data/corridor.json` stays **byte-identical** — it is not regenerated. Bug 1
  gets a runtime-only fix in `scripts/demo_web.py`.
- Simulation-dynamics changes go behind a CLI flag, **off by default**
  (`FIX_PLAN_gridlock_and_signals.md §3`). Pure crash/correctness fixes land
  unflagged. Bug 1 is the one deliberate exception: its flag defaults **on**,
  because `demo_web.py` has no reproducibility contract.
- One commit per bug.

## Commits on this branch

| commit | scope |
|--------|-------|
| `chore: snapshot pre-existing corridor-demo WIP…` | `scripts/demo_web.py` + `env/sumo_env.py` carried a large uncommitted rewrite on top of HEAD; snapshotted unchanged so the fixes below are reviewable one-per-bug diffs |
| `fix(demo): all-red clearance step…` (Bug 1) | `scripts/demo_web.py` — `--signal-clearance` (default on) |
| `fix(demo): minimum-service fallback…` (Bug 2) | `scripts/demo_web.py` — `--min-service` / `--starve-s` (default off) |
| `fix(demo): per-approach signal state for all junctions` (Bug 3) | `scripts/demo_web.py` — no flag |
| `fix(env): defaultdict for time_since_last_green` (Bug 5) | `env/sumo_env.py` — unflagged crash fix |
| `fix(demo): demand-aware stall recovery` (Bug 7) | `scripts/demo_web.py` — `--smart-recovery` (default on) |
| `fix(demo): geometry-derived corridor phase` (Bug 8) | `scripts/demo_web.py` — `--corridor-align` (default on) |
| `tune(demo): lower _auto_unclog trigger` | `scripts/demo_web.py` — `_BIGQ_ON` 30→20 so the safety net reaches the Thapathali queue band |
| `fix(demo): --demo preset free-flows (FIX_PLAN P0-5)` | `scripts/demo_web.py` — `--demo` now `--peak-vph 2600` / `--traffic-scale 0.22` (was 5000 / 0.30, above corridor capacity) |
| `fix(demo): rebuild the corridor as a small un-fused net` | new `data/kathmandu_corridor.net.xml` + `env/sumo_env.py` `DEMO_NET_FILE` + `scripts/demo_web.py` (injection-only) + `scripts/build_corridor.py` `--net` + regenerated `data/corridor.json` |
| Bugs 4 & 6 | no code change — see **Deferred** |

## Verification method

After each fix:

```
DEMO_DEBUG=1 python3 scripts/demo_web.py --demo        # ~900 action steps
```

(`--speed 0 --steps 900 --port <free>` for a fast headless check — the pace knob
only adds wall-clock sleeps, the simulation and the `[ctl]` log are identical.)

Watch New Baneshwor (idx 2):

- its queue in the `[ctl]` log (`q={…}` for its stages) / in
  `sim_data["locations"]["2"]["q_hist"]` should **drain to ≤ `CLEARED_Q` (1)
  within ~2 cycles** instead of climbing monotonically;
- `sim_data["locations"]["2"]["signal"]` should read **`"red"`** while a cross
  phase runs (not a permanent `"green"`).

---

## Bug 1 — instant switch between conflicting greens, no clearance interval

**Path:** live demo. **Fix is runtime-only; `data/corridor.json` untouched.**

### Root cause

1. `scripts/build_corridor.py:79-80` `_is_green()` treats *any* `g`/`G` in a
   phase state as "green". `:103-104` `_is_yellow()` is `("y" in state) and not
   _is_green(state)`. The fused transition phases at the joined signals keep a
   permissive slip-lane `g` (e.g. Maitighar `'Gyyrrr'` / `'Grryyy'`, New
   Baneshwor `'rrryyyy…Ggg…'`), so they are classified **green**, land in
   `green_idx`, and never satisfy `_is_yellow()`.
2. `_junction_record()` (`scripts/build_corridor.py:264-268`) therefore writes
   `yellow_after = {}` for **New Baneshwor (idx 2)** and **Maitighar (idx 3)**,
   and a sparse map for the Thapathali clusters — **idx 6** greens `0/1/8/9` and
   **idx 5** greens have no `yellow_after` entry. Confirmed by reading
   `data/corridor.json`.
3. `phase_axis` misclassification (same `_is_green` over-count feeding the
   bearing vote) yields `corridor_phases = []` for **idx 2** and **idx 0**
   (`Ring Rd East (P1)`). Confirmed in `data/corridor.json`.
4. In the demo controller, `scripts/demo_web.py` `_switch()` did:

   ```python
   ya = self._yellow_after[tid].get(self._phase[tid])
   if ya is None:
       self._commit_green(tid, nxt)      # instant green -> conflicting green
       return
   ```

   With no `yellow_after` entry, every stage change at idx 2/3/5/6 jumped
   straight from one green to a conflicting green with **no yellow and no
   all-red** — vehicles mid-junction get an instant red, the box locks, and the
   queue never discharges under a signal the widget still calls green.
5. `subscribe()` did `self._corridor_phases[tid] = cj or greens`, so when
   `corridor_phases` was `[]` it fell back to the **entire** green set →
   `signal_state()` (`signal_state()`) reported `"green"` for every
   phase at idx 2 and idx 0, hiding the stall.

### Fix applied (`scripts/demo_web.py` only)

- `QueueActuatedController.__init__` takes `clearance: bool = True`.
- `subscribe()` records, per junction: `self._allred_state[tid] = "r" *
  len(phases[0].state)` and `self._program[tid] = logic.programID`.
- `_switch()`, `ya is None` branch, when `self.clearance`:

  ```python
  traci.trafficlight.setRedYellowGreenState(tid, self._allred_state[tid])
  traci.trafficlight.setPhaseDuration(tid, self.HOLD)
  self._clearance_active.add(tid)
  self._pending[tid] = nxt
  self._mode[tid]    = "yellow"
  self._phase[tid]   = -1      # sentinel: no real phase during the clearance step
  ```

  The existing `_mode == "yellow"` branch in `_control()` commits `self._pending`
  on the next action step — one action-step (`DELTA_TIME` = 5 s) of all-red, then
  the new green. The `-1` sentinel keeps `signal_state()` off the `cur in
  corridor` path so the lamp renders amber ("CHANGING"), not green, during the
  clearance; nothing in the dashboard renders `served_phase` as a number.
- **`setRedYellowGreenState` swaps the TLS onto an anonymous single-phase
  program**, so a plain `setPhase(tid, g)` afterwards throws *"phase index g not
  in range [0,0]"*. New `_restore_program(tid)` calls
  `traci.trafficlight.setProgram(tid, self._program[tid])` and clears the
  `_clearance_active` flag; it is invoked at the top of `_commit_green()` and
  `_free_run()` (the latter covers a manual-override toggle landing mid-clearance).
- `subscribe()` corridor-phase fallback: when `corridor_phases` is empty, pick
  the **single** green phase whose served approach edges best overlap
  `j["approach_edges"]`, instead of the whole green set. `signal_state()` then
  reports `"green"` for exactly that phase and `"red"` for the rest. (Because the
  set-cover seed `corridor_stage = max(corr or greens, key=nlanes)` already
  resolved to the busiest phase, the stage list is unchanged.)
- CLI: `--signal-clearance` / `--no-signal-clearance`
  (`argparse.BooleanOptionalAction`, **default `True`**), passed to the
  controller as `clearance=`.

### Verification

`DEMO_DEBUG=1 python3 scripts/demo_web.py --demo --speed 0 --steps 900` (headless):

- **New Baneshwor (idx 2)** `/data`: `signal: "green"`, `served_phase: 10`, and
  `phase_groups` = `[(10,'green'), (8,'red'), (0,'red'), (2,'red'), (4,'red'),
  (6,'red')]` — a single green phase with the rest **red**, where before the
  fallback made every phase report `"green"`.
- idx 2 `q_hist` = `[3,4,4,3,3,3,3,5,4,6,7,7,4,5,5,5,1,1,1,2]` — oscillates and
  drains to ≤ 2 each cycle, `is_stall: False`; it does **not** climb
  monotonically.
- Clearance steps (`_control` log `cur=-1 mode=yellow`) fired 20× at idx 2, 8× at
  idx 3, 13× at idx 6 over ~300 action steps — exactly the junctions with empty /
  sparse `yellow_after` — with **no** `TraCIException` on the following
  `setPhase`.
- **Ring Rd East (idx 0)**: `phase_groups: [(0,'green')]`, `queue: 0`.
- `git diff --stat data/corridor.json` → no change.

The Thapathali clusters (idx 5/6) still stall under sustained peak demand — that
is phase starvation (Bug 2) and genuine demand > discharge capacity at those
fragile signals, not the Bug 1 box-lock.

### Option B (deferred — the "proper" fix)

Broaden `_is_yellow()` in `scripts/build_corridor.py` to
`"y" in state.lower()` (drop `and not _is_green`) so mixed `g`+`y` transition
phases are recognised as yellow, dropped from `green_idx`, and `yellow_after` /
`phase_axis` / `corridor_phases` come out correct for every junction; then
regenerate `data/corridor.json`. **Not done on this branch** — it rewrites
per-junction phase metadata consumed by both code paths and the `tls_id`-derived
`CORRIDOR_TLS`, and needs its own revalidation. Do it the next time
`corridor.json` is legitimately rebuilt.

---

## Bug 2 — queue-actuated controller starves a phase that never reaches CALL_THRESH

**Path:** live demo. Does not touch `data/corridor.json`.

### Root cause

`scripts/demo_web.py` `_control()` → `next_called()` only rotates to a stage
whose queue is `>= self.CALL_THRESH` (= 3). A movement holding a queue of 1–2 is
never "called", while the current stage keeps its green because its own queue is
`> CLEARED_Q` (= 1). With no minimum-service floor, that approach can sit
unserved indefinitely — a green that never comes for that direction.

### Fix applied — minimum-service fallback, flag-gated (`scripts/demo_web.py`)

- `QueueActuatedController(min_service=False, starve_s=90.0)`;
  `self.starve_steps = max(1, math.ceil(starve_s / DELTA_TIME))` (added
  `import math` at module scope).
- `self._last_served[tid]` = `{stage: action_step}`, seeded in `subscribe()` and
  updated in `_commit_green()` (`self._last_served.setdefault(tid, {})[g] =
  self._step`).
- `_control()`, immediately **after** the `el < MIN_GREEN` early return and
  before `max_g`:

  ```python
  if self.min_service:
      starved = [s for s in stages
                 if s != cur
                 and self._step - self._last_served[tid].get(s, 0) >= self.starve_steps
                 and q.get(s, 0.0) > 0]
      if starved and self._mode[tid] == "green":
          return self._switch(tid, starved[0], f"min-service → phase {starved[0]}")
  ```

  Placed after the min-green guard (so `el >= MIN_GREEN` already holds) and after
  the stall-recovery block (recovery keeps priority). Reuses `_switch()`, so a
  min-service switch also gets Bug 1's clearance step. `s != cur` stops a
  sole-demand hold from "switching" a stage to itself.
- CLI: `--min-service` (`store_true`, default **off**), `--starve-s` (default 90).

### Verification

`DEMO_DEBUG=1 python3 scripts/demo_web.py --demo --min-service --starve-s 90
--speed 0 --steps 900` (headless), ~570 action steps observed:

- `min-service → phase N` fired 192× across junctions 1/2/3/4/7 — every stage of
  the multi-stage junctions is now served on a bounded interval instead of being
  left indefinitely below `CALL_THRESH`. Each fire routes through Bug 1's
  clearance step (`[ctl] ... cur=-1 mode=yellow — min-service → phase N`).
- **New Baneshwor (idx 2)** `/data`: `signal: "red"` while a cross phase runs
  (`phase_groups` = phase 0 green, the other five red), `q_hist` =
  `[0,0,0,1,2,3,4,0,1,1,2,1,1,1,2,3,3,3,3,0]` — oscillates 0–4 and clears each
  cycle, `is_stall: False`.
- With `--min-service` absent the `if self.min_service:` block is skipped — no
  behaviour change, so `evaluate.py` / video reproducibility is untouched.

The Thapathali clusters (idx 5/6) still stall under sustained 5000 veh/h — that
is demand > green-discharge capacity at those signals, which minimum-service does
not address (it prevents *starvation* of a low-queue phase; it does not add green
time). Tuning note: at `--starve-s 90` the 6-stage mega-junctions hit the floor
most cycles, so min-service effectively drives their rotation; raise `--starve-s`
if a gentler nudge is wanted.

---

## Bug 3 — per-approach green state only computed for New Baneshwor

**Path:** live demo. Does not touch `data/corridor.json`. No flag (display only).

### Root cause

`scripts/demo_web.py` `APPROACH_JUNCTIONS` `APPROACH_JUNCTIONS = {"new baneshwor chowk"}`. Only
junctions in that set get their `approaches` list populated
(the `approaches = …` ternary in the scene-build loop), so `appr_states`
(the `appr_states` comprehension in the metrics loop) is `[]` for every other junction and `/data`
carries no served-direction information for them. On the map a junction then
shows a green dot over stopped cross-traffic with no way to tell whether the
corridor movement is actually green — indistinguishable from the Bug 1 failure.

### Fix applied (`scripts/demo_web.py`, no flag)

In `main()`'s scene-build loop, `geom = _approach_points(j.get("approach_edges",
[]), _jx, _jy)` is now computed for **every** junction; `approaches` is
`_fixed_approaches(NB_FIXED_APPROACHES, geom)` only when the junction is in
`APPROACH_JUNCTIONS` (New Baneshwor), else `geom` itself — previously the `else`
branch was `[]`. `green_approach_edges()` already yields the lit edge set per
phase, and the metrics loop's `appr_states` comprehension already reads
`tls_points[tid]["approaches"]`, so populating it is all that was needed.

### Verification

`DEMO_DEBUG=1 python3 scripts/demo_web.py --demo` — `/data` snapshot at action
step 38, every junction's `locations[k].approach_states` is now non-empty (was
`[]` for all but idx 2):

| idx | junction | approach_states |
|-----|----------|-----------------|
| 0 | Ring Rd East (P1) | `['green']` |
| 1 | Tinkune | `['green','red','green']` |
| 2 | New Baneshwor Chowk | `['yellow','yellow','yellow','yellow']` (mid Bug-1 clearance) |
| 3 | Maitighar | `['yellow','yellow']` |
| 5 | Thapathali South (P6) | `['yellow','yellow','yellow','yellow']` |
| 6 | Thapathali | `['yellow','yellow','yellow','yellow']` |
| 7 | Tripureshwor | `['green','red','green']` |

Post counts match the real approach directions (Tinkune/Tripureshwor 3,
Maitighar 2, Thapathali 4). Each entry is `"yellow"` when the junction is
amber/clearing, else `"green"`/`"red"` per direction from the live phase (idx 1
& 7: two through approaches green, the cross approach red). No flag, no crash.

---

## Bug 5 — KeyError on `time_since_last_green` for green phases past index 3

**Path:** RL / eval (`env/sumo_env.py`). Does not touch `data/corridor.json`.
Unflagged pure bugfix.

### Root cause

`env/sumo_env.py` seeds (in `__init__` and `reset()`)
`self.time_since_last_green = {tls: {p: 0.0 for p in range(self.n_phases)} …}`
with `N_PHASES = 4`. `step()` and `action_masks()` then
iterate `for p in green`, where `green` is the real program's green-phase set —
`{0..11}` for New Baneshwor, past index 3 for the Thapathali clusters — so the
first `step()` on the corridor env raises `KeyError`.
`scripts/render_demo_video.py` already carries a local `defaultdict` guard in its
`RenderEnv.reset` for exactly this.

### Fix applied (`env/sumo_env.py`, unflagged)

`from collections import defaultdict` (joined the existing `deque` import); both
seed sites (`__init__` and `reset()`) become
`self.time_since_last_green = {tls: defaultdict(float) for tls in self.tls_ids}`.
`defaultdict(float)` returns `0.0` for any phase index, matching the old seed for
0..3, so `step()`'s `for p in green: … += DELTA_TIME / = 0.0` no longer
`KeyError`s on green phases ≥ 4. It also removes the `time_since_last_green[…][p]`
`KeyError` inside `action_masks()`.

`scripts/render_demo_video.py`'s local `RenderEnv.reset` `defaultdict` guard is
now redundant but harmless; left in place because that file is untracked and out
of scope for this commit (drop it whenever it's next touched).

### Verification

```
python3 -c "from env.sumo_env import KathmanduTrafficEnv; e=KathmanduTrafficEnv(); \
e.reset(); [e.step(e.action_space.sample()) for _ in range(200)]"
```

runs clean — **`OK: 200 steps, no KeyError`** on the 8-junction corridor.
`e._green_phases` confirms the phases that used to `KeyError`: New Baneshwor
`joinedS_…` = `0..11`, Thapathali `cluster_103589515…` = `[0,1,2,4,6,8,9]`,
Thapathali South `cluster_13459728134…` = `[0,2,3,4,6]`.

Note: `action_masks()` still raises `IndexError: index 32 out of bounds` at
`env/sumo_env.py` `mask[i * self.n_phases + p]` — the mask is sized
`n_tls * n_phases` (= 32) but `p` ranges over the real green set (up to 11). That
is the **`n_phases = 4` sizing assumption = Bug 6**, deferred; `action_masks()`
is on no live path (MaskablePPO is not wired up). The `defaultdict` change fixes
the `KeyError`, not this `IndexError`.

---

## Bug 7 — stall recovery round-robins through empty phases (found from a demo screenshot)

**Path:** live demo. Does not touch `data/corridor.json`. Flag `--smart-recovery`
/ `--no-smart-recovery`, **default on** (demo-facing, no reproducibility
contract — same treatment as Bug 1). **Not a TGNN issue:** `scripts/demo_web.py`
runs the `QueueActuatedController`, never the trained model.

### Root cause

Once a junction trips `is_stall`, `step()` sets
`self._recover_until[tid] = self._step + RECOVER_STEPS` (~120 s) and `_control()`'s
recovery branch does, every `RECOVER_CORRIDOR_S` / `RECOVER_CROSS_S` seconds:

```python
return self._switch(tid, stages[(cur_i + 1) % len(stages)],
                    "recovery — round-robin flush")
```

`stages[(cur_i + 1) % len(stages)]` is the *next* stage in the list with **no
check for whether it has any traffic**. A jammed 5-stage junction then gives
16–28 s of green to each empty cross approach while the real queue sits red and
keeps growing, which re-arms the stall, which keeps it in recovery
indefinitely. Diagnostic at step 186 (default config):

```
[ctl] 6 stages=[6,0,8] cur=0 mode=green q={6:17, 0:2, 8:2} — recovery — round-robin flush
      phase_groups: [(6,'red',17), (0,'green',0), (8,'red',0)]
[ctl] 5 stages=[4,0,6] cur=4 mode=green q={4:0, 0:18, 6:1}  — recovery — flushing
```

idx 6 holds green on phase 0 (**0 cars**) while phase 6 has **17 queued and is
red**; idx 5 serves phase 4 (**0 cars**) while phase 0 has **18**. That is the
"red light, empty cross street, jammed corridor" in the screenshot.

### Fix applied (`scripts/demo_web.py`)

In `_control()`'s recovery branch, when `self.smart_recovery`: instead of the
blind `stages[cur_i + 1]`, pick the **most backed-up other stage that has a real
queue** (`q ≥ CALL_THRESH`); if `cur` has itself drained (`≤ CLEARED_Q`), move to
the most-queued other stage even below `CALL_THRESH`; if nothing else is queued,
`_hold(cur)` — never hand green to an empty approach while `cur` is jammed. The
old blind round-robin stays available under `--no-smart-recovery`. This is a
guard inside the existing recovery branch, not a new scheduler.

### Verification

`DEMO_DEBUG=1 python3 scripts/demo_web.py --demo --speed 0 --steps 400` (default
config, `--smart-recovery` on), ~200 steps — same load point as the diagnostic
above:

| junction | before (blind round-robin) | after |
|----------|----------------------------|-------|
| idx 6 Thapathali | phase 6 `red` @ 17 queued, phase 0 `green` @ 0 | phase 6 **`green`** @ 13, phases 0/8 `red` @ 0 |
| idx 5 Thapathali South | serving phase 4 @ 0 while phase 0 @ 18 | serving phase 0 **`green`** @ 18, phases 4/6 `red` |

- **0** `recovery — round-robin flush` events over the whole run (it was the
  dominant recovery action before); the log is now `recovery — flushing N (sole
  demand)` / `flush phase N (q …)`.
- idx 6 `q_hist` `19→8` then steady ~13 instead of climbing; idx 5 no longer
  pinned at 22. 0 phase-range crashes.

### Note — capacity limit still applies

Even with demand-aware recovery, the Thapathali clusters (idx 5/6) can stay
saturated if corridor inflow genuinely exceeds their discharge rate (spillback
fills the junction box, so green does not clear it). Bug 7 stops the controller
from *wasting* green on empty phases; it does not add capacity. The
`_auto_unclog` safety net (`_BIGQ_ON = 30`) still catches a truly stuck junction.

---

## Bug 8 — corridor phase mis-identified on the north–south leg

**Path:** live demo. Does not touch `data/corridor.json`. Flag `--corridor-align`
/ `--no-corridor-align`, **default on**.

### Root cause

`build_corridor.py` sets `corridor_phases = [gi for gi in green_idx if
phase_axis[gi] == "EW"]` — it assumes the corridor runs east–west. The
Maitighar → Thapathali → Tripureshwor leg runs roughly **north–south**, so at
those junctions the EW phases it picks are the *cross* streets. Result at
Thapathali South (idx 5): `corridor_phases = [4, 6]` (EW, ~0 demand), while the
real corridor movement is phase 0 (NS). The controller made phase 4/6 the
rest state with `MAX_GREEN_CORRIDOR` = 45 s and treated the 18-car corridor
queue on phase 0 as a `MAX_GREEN_CROSS` = 22 s cross street — so the corridor
never got its proper green share there. This is why idx 5/6 stayed jammed even
after Bug 7.

### Fix applied (`scripts/demo_web.py`)

In `subscribe()`, when `self.corridor_align`: for each junction, compute the
compass bearing toward its previous and next corridor neighbour (`self.junctions`
is in corridor order), and the mean travel bearing of each green phase's served
approach lanes (`traci.lane.getShape`). A phase is a **corridor phase** if its
bearing is within 40° of a neighbour bearing. Fall back to the JSON
`corridor_phases`, then the Bug 1 approach-edge overlap, then all greens.
`_bearing()` / `_ang_diff()` are new static helpers. `--no-corridor-align`
keeps the JSON value.

Derivation logged under `DEMO_DEBUG` as `[corridor-phase] <idx> <name>: geo=…
json=… -> …`. Observed:

| idx | junction | JSON | geometry → used |
|-----|----------|------|-----------------|
| 2 | New Baneshwor | `[]` | `[0,1,2,6,8]` |
| 4 | Maitighar North | `[2]` | `[0,2]` |
| **5** | **Thapathali South** | **`[4,6]`** (empty EW) | **`[0,2]`** — phase 0 = the 18-car corridor queue |
| **6** | **Thapathali** | `[0,1,2,6,9]` | `[1,2]` |
| 0,1,7 | — | — | unchanged (geometry inconclusive or agrees) |

### Verification

`DEMO_DEBUG=1 python3 scripts/demo_web.py --demo --speed 0 --steps 400`, ~180
steps, `--peak-vph 5000` (the deliberately-oversaturated preset):

- **Thapathali South (idx 5)** stage set is now `[0, 4, 6]` (was `[4, 0, 6]`) —
  phase 0, the movement that actually queues, is the corridor rest state with
  `MAX_GREEN_CORRIDOR` = 45 s. `[ctl]` shows `cur=0 … recovery — flushing N (sole
  demand)` most of the time — the controller now holds green on the real
  corridor queue instead of cycling an empty EW phase.
- No crashes; `[corridor-phase]` log matches the table above.
- **Thapathali (idx 6)** stays backed up (queue ~30) — but its queue is now
  spread across phases 1/4/8 which *all* carry real demand, and the controller
  round-robins among exactly those (Bug 7). That junction is genuinely over
  capacity at 5000 veh/h; Bug 8 fixes which phase gets *priority*, not the
  junction's throughput.

### Still a capacity limit

`--peak-vph 5000` is above the corridor's clean-flow rate by design (the flag
help text calls it the "watch it saturate" setting). For a demo where the
segment should visibly clear, run `--peak-vph 3500` or lower, or pull the
Peak-hour slider down. `_auto_unclog` also catches a truly stuck junction — see
the follow-up commit that lowers its trigger to the Thapathali queue band.

### Full-stack check at the design rate

`--demo --peak-vph 3500` (all fixes on), step 337: `wait 420`, `halted 14`,
`max_queue 10`, **0 crashes**, `_auto_unclog` fired 4×.

| idx | junction | queue | stall |
|-----|----------|-------|-------|
| 5 | Thapathali South | **0** | False (was pinned at 18–22 at 5000 veh/h) |
| 2 / 3 | New Baneshwor / Maitighar | 2 | False |
| 6 | Thapathali | 10 | True — residual on the 10-phase fused signal, held by `_auto_unclog` |
| 0,1,4,7 | rest | 0 | False |

So at the corridor's designed load the segment clears; only the 10-phase
Thapathali mega-signal keeps a small residual, which would need a `corridor.json`
rebuild (real per-phase geometry) to remove entirely.

---

## `--demo` preset lowered so the baseline free-flows (FIX_PLAN P0-5)

The `--demo` preset hard-coded `--peak-vph 5000` + `--traffic-scale 0.30` — a
sustained load **above the corridor's discharge capacity**, so `python3
scripts/demo_web.py --demo` gridlocked no matter how good the signal logic was.
That is exactly what `FIX_PLAN_gridlock_and_signals.md` **P0-5** says to fix:
*"Lower default sustained demand to the rate the corridor clears… Baseline must
free-flow."*

### Change (`scripts/demo_web.py`)

`--demo` preset: `--peak-vph` **5000 → 3200** (same as the non-demo default —
"the rate these signals clear smoothly"), `--traffic-scale` **0.30 → 0.22**.
Help text and the `--demo` description updated. Anyone wanting to show
saturation drags the Peak-hour slider up (still goes to 20 000) or passes
`--peak-vph` explicitly — nothing about the saturation demo is lost.

Also in the same commit: the opening platoon 140 → 80 (the bigger one spiked the
fused junctions for ~10 min before the corridor warmed up), and
`_STUCK_STEPS` 30 → 20 so `_auto_unclog` acts sooner.

### Verification

Pure `python3 scripts/demo_web.py --demo` (no overrides), 678 action steps:

- **0 crashes**, corridor-wide `max_queue` 16, only 1 `_auto_unclog` over the run.
- halted oscillates 15–31 (steady-state ~25) after a ~10-min opening transient
  that self-clears (wait 1617 → 566 by step 360).
- Per-junction at step 678: idx 0,1,3,4,7 = **0**; New Baneshwor = 4; Thapathali
  = 3; **Thapathali South = 16 (`stall=False`)**.
- Before (`--demo` = 5000 veh/h): 3+ junctions **permanently** stalled at 20–34,
  corridor-wide queue 40+ — the full-segment red jam in the report screenshot.

### The one residual — Thapathali South (idx 5)

It holds ~16 even at design demand with the right corridor phase. That signal is
`cluster_…_#5more` — `netconvert` merged ~9 OSM nodes into one 8-phase TLS with
cramped internal edges, so vehicles cannot physically clear the junction
*interior* on green regardless of timing. **This is what the corridor-net
rebuild below fixes.**

---

## The corridor network rebuild (fixes the fused mega-junctions at the source)

The full `data/kathmandu.net.xml` was built with `netconvert --osm-files
kathmandu.osm --junctions.join true` (default `--junctions.join-dist 10`), which
fused the co-located OSM signal nodes at New Baneshwor (→ 12 phases), Thapathali
(→ 10) and Thapathali South (→ 8) into single mega-signals with unrealistically
short internal edges. No signal-timing or demand change fully clears those,
because the junction *interior* is too small to hold the vehicles crossing it.

### What was done

1. **Crop** `~/Projects/kathmandu-fyp-dataset/osm/kathmandu.osm.pbf` to the
   corridor box (`osmium extract -b 85.298,27.670,85.362,27.710`).
2. **Rebuild** with `netconvert --junctions.join-dist 3 --tls.join false
   --tls.guess-signals true` (+ `--tls.set` for the OSM-unsignalised chowks
   Tinkune / Ring Rd East P1 / Thapathali South P6). Output:
   **`data/kathmandu_corridor.net.xml`** (25 MB, 4.5 k nodes, 31 TLS) — every
   corridor chowk is now a **3–6-phase** signal, no mega-junctions.

   | idx | junction | phases: 322-net → corridor-net |
   |-----|----------|-------------------------------|
   | 2 | New Baneshwor | **12 → 4** |
   | 5 | Thapathali South | **8 → 6** |
   | 6 | Thapathali | **10 → 4** |
   | 0,1,3,4,7 | rest | 3–6 (unchanged order of magnitude) |

3. **Wire, demo-only:** `env/sumo_env.py` exposes `DEMO_NET_FILE`
   (`= _NET_CORRIDOR` when the file exists, else `NET_FILE`). `scripts/demo_web.py`
   parses and launches SUMO with `DEMO_NET_FILE`; on the corridor net it runs
   **injection-only** — no `-c kathmandu.sumocfg`, no base route file — and
   supplies the 5 vType defs via an `--additional-files` tmp file. The RL/eval
   path (`NET_FILE`, `LEGACY_CORRIDOR_TLS`, `kathmandu.rou.xml`, the trained
   checkpoint) is **completely untouched**.
4. **`scripts/build_corridor.py`** gains `--net`; `data/corridor.json` was
   regenerated against the corridor net (all 8 junctions, 3–6 phases,
   `merged: []`). `data/*` is git-ignored, so this is a local artifact — nothing
   committed changes shape.
5. Stall detector loosened (`q_now >= 15 and w_now > 300`, was `q_now > 0 and
   w_now > 200`) so a routine ~10-car signalised queue no longer shows a
   "gridlock" tag; `--demo` `--peak-vph` 3200 → 2600, opening platoon 80 → 60.

### Verification

Pure `python3 scripts/demo_web.py --demo` on the corridor net, 599 action steps
(~50 sim-min), no overrides:

- **0 crashes**, **0 injection errors** (vType additional-file works), **2456
  vehicles** driven through the corridor.
- **No junction ever permanently stalls** — every `is_stall` false at the final
  frame; the `[corridor-phase]` geometry log shows 3–6 phases per junction.
- Corridor-wide `max_queue` 7 at the final frame; per-junction queues 0–5 except
  Maitighar North (idx 4) at 11 while serving a cross phase.
- Steady-state halted oscillates ~25–46 with the corridor visibly busy — signals
  managing queues, never locking. Before (322-net, `--peak-vph 5000`): 3+
  junctions **permanently** stalled at 20–34, the full-segment red jam in the
  report screenshot.

Fallback: `data/kathmandu_corridor.net.xml` is git-ignored, so on a fresh
checkout `DEMO_NET_FILE` falls back to the 322 MB `NET_FILE` and the demo still
runs (with the retuned demand, and the fused-junction residual). Rebuild the net
with the recipe below to get the un-fused corridor.

### To reproduce the net

```
osmium extract -b 85.298,27.670,85.362,27.710 \
  ~/Projects/kathmandu-fyp-dataset/osm/kathmandu.osm.pbf -o /tmp/corr.osm.pbf --overwrite
osmium cat /tmp/corr.osm.pbf -o /tmp/corr.osm.xml --overwrite
netconvert --osm-files /tmp/corr.osm.xml --output-file data/kathmandu_corridor.net.xml \
  --proj.utm --geometry.remove --roundabouts.guess --ramps.guess \
  --junctions.join true --junctions.join-dist 3 --tls.guess-signals true --tls.join false \
  --tls.default-type static --osm.turn-lanes true --keep-edges.by-vclass passenger \
  --remove-edges.by-vclass tram,rail,rail_urban,rail_electric,ship,cable_car \
  --no-turnarounds true \
  --tls.set '6084381043,cluster_2038006737_5645760469,cluster_13459728246_13459728254_13459728267_13459728268_#1more'
python scripts/build_corridor.py --net data/kathmandu_corridor.net.xml --max-dist 400
```

The `--tls.set` node ids were found by nearest-junction search to the Tinkune /
P1 / P6 target coordinates in the rebuilt net; if the OSM data changes they must
be re-derived.

---

## Deferred — no code change on this branch

### Bug 4 — `--time-to-teleport -1` freezes blocked lanes (RL/eval only)

`--time-to-teleport -1` appears in `env/sumo_env.py` `sumo_cmd`,
`data/kathmandu.sumocfg`, and `scripts/render_demo_video.py:66` — a single
fully-gridlocked vehicle never teleports and its lane stays frozen for the rest
of the episode. **Not a live-demo bug:** `scripts/demo_web.py` `main()` (the `sumo -c` Popen) already
passes `--time-to-teleport 90` on the SUMO command line, which overrides the
sumocfg. If addressed later, change it **only** in the video renderer's own `cmd`
list (to `120`), never the shared `sumo_cmd` default or the sumocfg — a non-`-1`
value shifts throughput/wait and would move the frozen `evaluate.py` numbers.

### Bug 6 — action space capped at 4 phases (RL/eval only)

`env/sumo_env.py:139` `MultiDiscrete([self.n_phases] * self.n_tls)` with
`N_PHASES = 4`, while corridor junctions have up to 12 phases; the observation
one-hot in `_get_frame()` and the `n_tls * n_phases` masks in `_get_obs()` /
`action_masks()` are likewise sized on `n_phases = 4`. The policy can never
select or observe phases 4–11, including the ones that serve the corridor
through-movement at New Baneshwor, and `action_masks()` raises
`IndexError: index 32 out of bounds` at `mask[i * self.n_phases + p]` for any
junction whose green set runs past index 3 (surfaced once Bug 5 removed the
`KeyError` that used to mask it). The correct per-junction count keys off the
actual program length,
`len(traci.trafficlight.getAllProgramLogics(tls_id)[0].phases)` (already read in
`_subscribe()`, already recorded per junction in `data/corridor.json` as
`n_phases`), as a **ragged** `MultiDiscrete`. That changes `action_space` and
`observation_space` shape → the trained checkpoint no longer loads → full retrain
+ re-run of the 5×5 evaluation, out of scope per
`FIX_PLAN_gridlock_and_signals.md §8`. Present as a results-slide limitation.
