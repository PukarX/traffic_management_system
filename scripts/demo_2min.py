"""
Short ~2-minute run of the Tinkune -> Tripureshwor corridor demo.

A thin wrapper around ``scripts/demo_web.py``: it seeds an opening platoon so the
map is busy from 0:00, picks ``--steps`` so the simulation *finishes* in roughly
``--minutes`` of wall-clock at the chosen ``--speed``, and prints a walkthrough
timed for a 2-minute showing instead of the 10-minute one.

Run:
    python3 scripts/demo_2min.py                 # ~2 min, port 8888
    python3 scripts/demo_2min.py --minutes 3     # a bit longer
    python3 scripts/demo_2min.py --port 8899 --speed 10

Then open the printed http://localhost:<port>.  Every flag ``demo_web.py`` knows
(``--peak-vph``, ``--traffic-scale``, ``--teleport``, ``--inject-mode`` ...) is
passed straight through and overrides the presets below.  When the run ends the
dashboard freezes on the final frame (pill shows COMPLETE) and the server stays
up until Ctrl+C.
"""

from __future__ import annotations

import argparse
import os
import sys

_SCRIPTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _SCRIPTS)

import demo_web  # noqa: E402  (also pulls in env.sumo_env / SUMO_HOME)

# Presets that make a short showing lively; any of these passed on the command
# line wins (argparse in demo_web takes the last occurrence).
_PRESET = ["--traffic-scale", "0.30", "--peak-vph", "5000"]
_OPENING_PLATOON = 140          # vehicles injected across the corridor at step 0


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--minutes", type=float, default=2.0,
                    help="target wall-clock length of the run (default 2.0)")
    ap.add_argument("--speed", type=float, default=7.0,
                    help="real-time multiplier (default 7.0)")
    ap.add_argument("--port", type=int, default=8888, help="web server port")
    known, passthrough = ap.parse_known_args()

    if known.minutes <= 0 or known.speed <= 0:
        ap.error("--minutes and --speed must be positive")

    steps = max(1, round(known.minutes * 60.0 * known.speed / demo_web.DELTA_TIME))
    sim_minutes = steps * demo_web.DELTA_TIME / 60.0

    # Busy from 0:00 — same trick as demo_web.py --demo.
    demo_web._burst_queue.append(("ALL", _OPENING_PLATOON))

    print(f"""
━━━ 2-MINUTE DEMO · Tinkune → Tripureshwor corridor ━━━━━━━━━━━━━━━━
 run:  ~{known.minutes:.0f} min wall-clock  ·  {steps} steps  ·  ~{sim_minutes:.0f} sim-min  ·  {known.speed:g}× real time
 0:00  Map fills with the opening platoon; {len(demo_web.load_corridor_junctions())} adaptive signals,
       vehicles coloured by speed. Watch a couple of junction cards on
       the CONTROL tab — live lamp, countdown, which approach is served.
 0:40  Drag "Peak-hour demand" up — queues build, signals re-prioritise
       the longest approach.
 1:10  Toggle "Adaptive control" to FIXED-TIME; on METRICS watch total
       waiting time climb, then toggle back and watch it recover.
 1:40  "Release 100" or a "+50" on one card — that signal reacts within
       a cycle. Glance at METRICS throughput / fleet mix.
 ~{known.minutes:.0f}:00 Run ends — dashboard freezes on the final frame (COMPLETE).
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
""", flush=True)

    sys.argv = [
        "demo_web.py",
        "--steps", str(steps),
        "--speed", str(known.speed),
        "--port", str(known.port),
        *_PRESET,
        *passthrough,
    ]
    demo_web.main()


if __name__ == "__main__":
    main()
