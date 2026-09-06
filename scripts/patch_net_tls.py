"""
Add traffic signals at real Kathmandu chowks that the OpenStreetMap extract
leaves unsignalised, then let the rest of the pipeline pick up the new network.

OSM tags Tinkune as a grade-separated interchange and New Baneshwor chowk as a
plain priority junction, so neither carries a ``<tlLogic>`` in
``data/kathmandu.net.xml``.  This runs ``netconvert --tls.set`` on the two
junction nodes closest to those chowks, writing ``data/kathmandu_tls.net.xml``.
``env/sumo_env.py`` then prefers that file automatically, and
``scripts/build_corridor.py`` will snap the corridor's Tinkune / New Baneshwor
entries onto the freshly-generated signals.

Run once (needs ``data/kathmandu.net.xml`` unzipped; ~2-5 min, ~2 GB RAM):

    python3 scripts/patch_net_tls.py
    python3 scripts/build_corridor.py        # regenerate data/corridor.json

Add ``--nodes id1,id2,...`` to signalise different junctions.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "data", "kathmandu.net.xml")
OUT = os.path.join(ROOT, "data", "kathmandu_tls.net.xml")

# Junction nodes on the ARTERIAL near each real chowk (verified against edge
# priorities/lane counts in the net):
#   cluster_317530944_5645771107_9992835084_9992835087
#         -> Tinkune, where the Ring Rd (prio-13, 4-lane) meets the airport road
#            (the plain node 1317078337 nearby is only 1-lane local streets)
#   1281233885
#         -> a clean junction on Madan Bhandari Rd ~110 m south of New Baneshwor
#            chowk. Kept as a belt-and-braces signal on the arterial: netconvert
#            already fuses the ~7 co-located OSM "traffic_signals" nodes at the
#            chowk itself into one 12-phase joined logic (joinedS_313735983_...),
#            which build_corridor.py locates by lane centroid and uses as the
#            real "New Baneshwor Chowk" signal (dist ~1 m).
#
# Plus five junctions from user-supplied GPS points along the Ring Rd /
# Madan Bhandari corridor (each is the net node closest to the point, all
# within ~25 m; the OSM extract left them as plain priority junctions):
#   9992835108   -> 27.68383, 85.34900
#   10929034961  -> 27.68586, 85.34689
#   10901289775  -> 27.69475, 85.32017  (~55 m from an existing signal)
#   cluster_13459728134_13459728233_13459728246_13459728254_#5more
#                -> 27.69072, 85.31769
#   2741635587   -> 27.69397, 85.31422
# (Points near 27.69417/85.32033 and 27.69386/85.31394 were already
# signalised; a dead-end at 27.69061/85.31756 can't be signalised.)
DEFAULT_NODES = ",".join([
    "cluster_317530944_5645771107_9992835084_9992835087",
    "1281233885",
    "9992835108",
    "10929034961",
    "10901289775",
    "cluster_13459728134_13459728233_13459728246_13459728254_#5more",
    "2741635587",
])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--nodes", default=DEFAULT_NODES,
                    help=f"comma-separated junction ids to signalise "
                         f"(default: {DEFAULT_NODES})")
    ap.add_argument("--src", default=SRC, help="input .net.xml")
    ap.add_argument("--out", default=OUT, help="output .net.xml")
    ap.add_argument("--cycle", type=int, default=90,
                    help="generated fixed-time cycle length, seconds (default 90)")
    args = ap.parse_args()

    if not shutil.which("netconvert"):
        sys.exit("netconvert not found on PATH — install SUMO first")
    if not os.path.exists(args.src):
        sys.exit(f"{args.src} not found — unzip data/kathmandu_data.zip first")

    cmd = [
        "netconvert",
        "-s", args.src,
        "--tls.set", args.nodes,
        "--tls.default-type", "static",
        "--tls.cycle.time", str(args.cycle),
        "-o", args.out,
    ]
    print(" ".join(cmd), flush=True)
    r = subprocess.run(cmd)
    if r.returncode != 0:
        sys.exit(f"netconvert failed ({r.returncode})")

    size_mb = os.path.getsize(args.out) / 1e6
    print(f"\nwrote {os.path.relpath(args.out, ROOT)}  ({size_mb:.0f} MB)")
    print("env/sumo_env.py now prefers this net automatically.")
    print("next: python3 scripts/build_corridor.py")


if __name__ == "__main__":
    main()
