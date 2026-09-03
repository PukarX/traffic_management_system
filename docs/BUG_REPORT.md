Read docs/BUG_REPORT.md. It describes six bugs causing "green light but cars
don't move" in the live demo, plus some minor issues.

Your job in this session is to produce a plan, not code. Do not edit any
source files.

Step 1 — verify, don't trust
The report was written by another pass over this codebase and may be wrong or
stale. For each of bugs 1-6, open the cited files and line ranges and confirm:
- the code still looks like what's described
- the causal chain actually holds
- the claimed symptom follows from it
Read at minimum: scripts/demo_web.py, scripts/build_corridor.py,
data/corridor.json, env/sumo_env.py, data/kathmandu.sumocfg, and FIX_PLAN.
For data/corridor.json, actually check the claims about yellow_after being
empty for junctions 2 and 3 and corridor_phases being [] for junction 2.
Report anything you find that contradicts the write-up, and anything the
write-up missed.

Step 2 — separate the two code paths
There are two consumers of this signal logic: the live demo (demo_web.py) and
the RL/eval path (env/sumo_env.py, evaluate.py, video rendering). Bugs 1-3 are
demo-path; 4-6 are RL/eval-path; bug 1's root cause lives in build_corridor.py,
which feeds both. For each fix, state explicitly which path it touches and
whether it changes corridor.json — regenerating that file affects trained
checkpoints and prior results, so call that out.

Step 3 — write the plan to docs/FIX_PLAN_SIGNALS.md
One section per bug, ordered by (impact on demo × confidence in diagnosis), with:
- Root cause, in one or two sentences, citing file:line
- The fix, concretely enough that someone could implement it without rereading
  the whole file. Where there's more than one reasonable approach (e.g. fix
  _is_yellow at generation time vs. add an unconditional clearance step at
  runtime in _switch), give both and recommend one with a reason.
- Files touched
- How to verify it worked — the specific observable, not "run the demo".
  Prefer something checkable: a phase-transition log assertion, a queue-length
  delta at New Baneshwor, a corridor.json diff.
- Risk / blast radius, especially anything that could change RL results
- Dependencies on other fixes

Then add:
- A recommended sequence, with a "stop here and look at the demo" checkpoint
  after the first fix lands
- Which fixes go behind a feature flag, following the flag-gated convention
  already in FIX_PLAN
- Which of the minor issues are worth folding in vs. deferring, with reasons

Constraints
- Match the existing flag-gated approach in FIX_PLAN; don't invent a new
  convention.
- Don't propose a rewrite of the phase-selection logic. Bug 2 needs a minimum-
  service fallback, not a new scheduler.
- Bug 5 (KeyError) and bug 6 (action space cap) are coupled — n_phases = 4 is
  the shared assumption. Treat them together and say what the correct per-
  junction phase count should key off.
- If any fix requires retraining or invalidates existing evaluation numbers,
  say so in bold at the top of that section.

Ask me before assuming anything about how the demo is deployed or what the
FIX_PLAN's P0 numbering commits you to.