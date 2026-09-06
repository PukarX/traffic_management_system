# Fix Plan — Corridor Gridlock & Signal-State Visibility

**Deadline:** FYP defence in 3 days. Report still being finalised.
**Goal:** the live demo never permanently gridlocks, and the green/red state of
every junction is unmistakable on screen.
**Non-goal:** retraining, MaskablePPO, MARL, or re-running the 5×5 evaluation.
Those stay as documented future work.

---

## 1. The two problems

| # | Symptom | Where |
|---|---------|-------|
| P-A | Vehicles pile up and stop; some approaches never clear ("green light never comes") | backend control logic |
| P-B | Can't tell at a glance which junction is green / which way it's serving | frontend (2D dashboard + 3D) |

---

## 2. Root causes

**P-A (gridlock / starved phases)**
1. `env/sumo_env.py` tracks `time_since_last_green[tls][phase]` every step but **never acts on it** — nothing forces a starved phase to be served.
2. Bug: `env/sumo_env.py:~241` `self.time_since_last_green[tls_id][p] += DELTA_TIME` raises `KeyError` for junctions whose green phases go past index 3 (multi-phase junctions). Dict is pre-seeded only for `range(4)`.
3. `env/sumo_env.py` SUMO launch uses `--time-to-teleport -1` (never) → a single fully-blocked vehicle freezes its lane forever.
4. Injected / ambient demand can exceed corridor discharge capacity, so the baseline saturates before the user even touches a slider.
5. The trained RL model itself has no phase-coverage constraint (documented J8/J11 finding) — a real research result, **not** something to fix in code before the defence.

**P-B (signal state not visible)**
6. Junction state is shown mainly as a small coloured map dot; the per-junction card / lamp is not prominent, and the *served direction* isn't drawn on the map.
7. In 3D, the lit lamp isn't emissive/bright enough and the camera sits too far to read the signal heads.

---

## 3. Strategy

- **Live demo = `scripts/demo_web.py` (queue-actuated controller).** It is built to stay flowing. Present the RL model's gridlock as a **results slide** (your long-horizon finding), not live.
- **RL model video** gets a runtime *minimum-service override* so it flows end to end. This override is exactly the report's recommended remediation ("fairness term / phase-recency"), so it's honest to show it — labelled as such.
- All code changes behind a flag, **off by default**, so `evaluate.py` / training reproducibility and the numbers already in the report are untouched.
- One branch, one commit per item, so anything can be reverted fast.

```
git checkout -b fix/demo-robustness
```

---

## 4. Work items

### P0 — backend robustness (Day 1)

**P0-1 · Diagnose first (30 min)**
Run `python3 scripts/demo_web.py` at defaults ~900 steps with `DEMO_DEBUG=1`.
Record: does it gridlock? which junctions stall? at what `--peak-vph`? do the
dashboard signal cards render and update? Decide the exact target from this.

**P0-2 · Fix the KeyError (15 min)** — `env/sumo_env.py`
In `reset()` and `step()`, make the per-TLS timer a `defaultdict(float)`:
```python
from collections import defaultdict
self.time_since_last_green = {t: defaultdict(float) for t in self.tls_ids}
```
*Test:* 200-step eval/render run, no `KeyError`.

**P0-3 · Minimum-service override (1.5 h)** — new, flag-gated
Add `apply_min_service(action, env)` used by (a) `demo_web.py`'s controller loop
and (b) a thin wrapper around `model.predict` in the video renderer.
Rule, per junction *j*:
> if any green phase *p* has `time_since_last_green[j][p] > STARVE_S` (default 90 s)
> **and** that phase's approach queue > 0 → force `action[j] = p`.
Expose `--min-service / --starve-s`; **off by default**.
*Test:* 900-step run — log max gap between greens per junction; every junction
served green at least every ~`STARVE_S + cycle`; 0 permanently stalled vehicles.

**P0-4 · SUMO safety valves (15 min)** — `env/sumo_env.py` `sumo_cmd`
`--time-to-teleport 120` (was `-1`), add `--max-depart-delay 60`.
Align `demo_web.py`'s teleport value to 120.
*Test:* stuck vehicles clear on their own within ~2 min sim time.

**P0-5 · Demand ceiling (30 min)** — `scripts/demo_web.py`
Lower default sustained demand (`--peak-vph`) to the rate the corridor clears
with **0 auto-unclogs** over 2 sim-hours. Baseline must free-flow; congestion
should only appear when the user drags the slider up.
*Test:* 2 sim-hour run at the new default → `stats.recoveries == 0`.

**P0-6 · Regenerate the RL video with `--min-service` (background, ~20 min)**
`scripts/render_demo_video.py` — wrap the model action through
`apply_min_service`. Re-render. Should flow the full 5 min.

### P1 — frontend legibility (Day 2)

**P1-1 · Prominent per-junction signal card (1.5 h)** — `scripts/dashboard.html`
For each junction: a 40 px lamp chip (solid GREEN / AMBER / RED) + one line
`J4 · GREEN · 12 s left · serving N–S · queue 6`, refreshed every poll.
(Cards already exist — this is enlarging + always-visible + the "serving
direction" text.)

**P1-2 · Draw the green approach on the map (2 h)** — `scripts/dashboard.html`
Use `locations[k].approach_states` from `/data`: colour the currently-green
approach polylines bright green, the red ones dim. Makes "green follows the
queue" and neighbour coordination obvious.

**P1-3 · 3D emissive lamps (2 h, ONLY if demoing 3D)** — `frontend-3d/src/components/Map3D.jsx`
Lit lamp → `emissive` + higher `emissiveIntensity` + a floor glow ring in the
phase colour; check `CameraRig` framing is close enough to read signal heads.
Skip entirely if the 2D dashboard is your demo.

### P2 — after the defence (out of scope now)

MaskablePPO + phase-recency action mask, retrain, re-run 5×5 evaluation, update
Chapters 4–6. This is the real fix; the `action_masks()` stub is already in
`env/sumo_env.py`.

---

## 5. Schedule

| Day | Work | Stop by |
|-----|------|---------|
| **1 (today)** | P0-1 → P0-6. End state: 900-step demo run with no permanent gridlock; RL video re-rendered. Commit each. | evening |
| **2** | P1-1, P1-2 (P1-3 only if 2D done). Capture dashboard screenshots for report §4.12. Add one sentence to report §5.9 / §6.5: "a runtime minimum-service override was implemented and verified to remove the deadlock in the demo pipeline." | evening |
| **3** | Rehearse the demo run 3×. Poster. Report action items (log sheets, ethics, PPF, second-marker name). **No new code after midday.** | — |

---

## 6. Verification checklist

- [ ] 900-step `demo_web.py --min-service` run: 0 permanently stalled vehicles; every junction gets green ≤ ~120 s apart (from `DEMO_DEBUG` log).
- [ ] 2 sim-hour run at new default `--peak-vph`: `stats.recoveries == 0`.
- [ ] `KeyError` gone (200-step eval run clean).
- [ ] Dashboard: every junction shows lamp + countdown + served direction, updating each poll.
- [ ] Map: currently-green approach roads render green.
- [ ] `FYP_DEMO_TGNN_model_corridor.mp4` re-rendered, flows end-to-end.
- [ ] `git log` on `fix/demo-robustness`: one commit per item, diff reviewed.
- [ ] `evaluate.py` still runs unchanged with `--min-service` absent (reproducibility intact).

---

## 7. Risks & rollback

| Risk | Mitigation |
|------|------------|
| Editing `sumo_env.py` breaks training/eval reproducibility | Override is flag-gated, **off by default**. `evaluate.py` and the report's numbers are untouched. |
| Report cites `evaluation.json` figures | Do **not** re-run evaluation. The override is demo/video only. |
| 3D changes eat the whole day | P1-3 is optional; only if 2D is finished and you will actually show 3D. |
| A fix introduces a new bug close to the defence | Each item is its own commit on `fix/demo-robustness`; `git revert <sha>` restores instantly. Freeze code Day 3 midday. |

---

## 8. Explicitly out of scope (say this in the defence if asked)

Retraining, MaskablePPO, MARL, curriculum learning, calibrated demand, held-out
demand evaluation. All documented as future work with a phased roadmap in
Chapter 6.
