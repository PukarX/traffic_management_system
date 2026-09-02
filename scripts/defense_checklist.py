#!/usr/bin/env python3
"""
Pre-defense self-test checklist.

Run this the morning of your defense — ideally 30 minutes before — to catch
any environment issues before you stand in front of the panel.

Usage:
    source venv/bin/activate
    python3 scripts/defense_checklist.py

Each check prints PASS, FAIL, or WARN.
The script exits with code 0 if all critical checks pass, 1 otherwise.
"""

import os
import sys
import time
import subprocess
import importlib
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# ── Colour helpers ────────────────────────────────────────────────────────────
_GREEN  = "\033[92m"
_YELLOW = "\033[93m"
_RED    = "\033[91m"
_BOLD   = "\033[1m"
_RESET  = "\033[0m"

_failures = []
_warnings = []

def _ok(label, detail=""):
    suffix = f"  {detail}" if detail else ""
    print(f"  {_GREEN}PASS{_RESET}  {label}{suffix}")

def _fail(label, detail=""):
    suffix = f"\n         → {detail}" if detail else ""
    print(f"  {_RED}FAIL{_RESET}  {label}{suffix}")
    _failures.append(label)

def _warn(label, detail=""):
    suffix = f"\n         → {detail}" if detail else ""
    print(f"  {_YELLOW}WARN{_RESET}  {label}{suffix}")
    _warnings.append(label)

def _section(title):
    print(f"\n{_BOLD}{title}{_RESET}")
    print("  " + "─" * 56)


# ═════════════════════════════════════════════════════════════════════════════
# CHECK 1 — Required files
# ═════════════════════════════════════════════════════════════════════════════
_section("1. Required files")

REQUIRED_FILES = {
    # Critical — demo cannot run without these
    "data/kathmandu.net.xml":   ("CRITICAL", "Road network (307 MB) — sim cannot start"),
    "data/kathmandu.rou.xml":   ("CRITICAL", "Vehicle routes — no vehicles without this"),
    "data/kathmandu.sumocfg":   ("CRITICAL", "SUMO config file"),
    "env/sumo_env.py":          ("CRITICAL", "RL environment"),
    "scripts/demo_web.py":      ("CRITICAL", "Web dashboard server"),
    "scripts/dashboard.html":   ("CRITICAL", "Dashboard frontend"),
    "results/road_graph.json":  ("CRITICAL", "Prebuilt road graph for TGNN"),
    # Models — try TGNN first, then MLP, then any parallel final
    "results/defense/models_tgnn/ppo_kathmandu_parallel_final.zip": ("WARN", "TGNN defense model"),
    "results/defense/models_mlp/ppo_kathmandu_parallel_final.zip":  ("WARN", "MLP defense model"),
    # Results for Streamlit dashboard
    "results/evaluation.json":      ("WARN", "Evaluation results (needed for Streamlit)"),
    "results/learning_curve.json":  ("WARN", "Learning curve (needed for Streamlit)"),
    "results/evaluation_report.md": ("WARN", "Evaluation report"),
    # Defense figures
    "results/defense/ablation_mlp_vs_tgnn.png": ("WARN", "Defense figure"),
    "results/defense/obs_layout.png":            ("WARN", "Defense figure"),
    "results/defense/corridor_map.png":          ("WARN", "Defense figure"),
    "docs/defense_notes.md":    ("WARN", "Panel Q&A sheet"),
}

_model_found = False
for rel_path, (severity, description) in REQUIRED_FILES.items():
    full = os.path.join(ROOT, rel_path)
    if os.path.exists(full):
        size = os.path.getsize(full)
        size_str = f"{size/1024/1024:.1f} MB" if size > 1024*1024 else f"{size/1024:.0f} KB"
        _ok(rel_path, size_str)
        if "models" in rel_path and rel_path.endswith(".zip"):
            _model_found = True
    else:
        if severity == "CRITICAL":
            _fail(rel_path, description)
        else:
            _warn(rel_path, f"Missing — {description}")

# Also scan results/models/ for any final model as fallback
if not _model_found:
    fallback = os.path.join(ROOT, "results", "models", "ppo_kathmandu_parallel_final.zip")
    if os.path.exists(fallback):
        _ok("results/models/ppo_kathmandu_parallel_final.zip (fallback)")
        _model_found = True
    else:
        _fail("No trained model found anywhere",
              "Need at least one .zip in results/defense/models_*/ or results/models/")


# ═════════════════════════════════════════════════════════════════════════════
# CHECK 2 — Python dependencies
# ═════════════════════════════════════════════════════════════════════════════
_section("2. Python dependencies")

PACKAGES = [
    ("stable_baselines3", "stable-baselines3", True),
    ("torch",             "torch",              True),
    ("torch_geometric",   "torch-geometric",    True),
    ("gymnasium",         "gymnasium",          True),
    ("traci",             "traci / eclipse-sumo", True),
    ("sumolib",           "sumolib",            True),
    ("numpy",             "numpy",              True),
    ("streamlit",         "streamlit",          False),
    ("plotly",            "plotly",             False),
    ("psutil",            "psutil",             False),
]

for mod, pip_name, critical in PACKAGES:
    try:
        m = importlib.import_module(mod)
        ver = getattr(m, "__version__", "?")
        _ok(f"{mod}", f"v{ver}")
    except ImportError:
        if critical:
            _fail(mod, f"pip install {pip_name}")
        else:
            _warn(mod, f"pip install {pip_name}  (not critical for demo_web.py)")


# ═════════════════════════════════════════════════════════════════════════════
# CHECK 3 — SUMO binary
# ═════════════════════════════════════════════════════════════════════════════
_section("3. SUMO binary")

sumo_bin = shutil.which("sumo")
if sumo_bin:
    try:
        result = subprocess.run(["sumo", "--version"],
                                capture_output=True, text=True, timeout=10)
        ver_line = (result.stdout + result.stderr).splitlines()
        ver = next((l for l in ver_line if "Version" in l or "SUMO" in l), "unknown version")
        _ok("sumo binary", f"{sumo_bin} — {ver.strip()}")
    except Exception as e:
        _fail("sumo binary", f"Found at {sumo_bin} but could not run: {e}")
else:
    _fail("sumo binary", "Not found in PATH — brew install sumo  (macOS)")

sumo_home = os.environ.get("SUMO_HOME", "")
if sumo_home and os.path.isdir(sumo_home):
    _ok("SUMO_HOME", sumo_home)
else:
    _warn("SUMO_HOME not set", "env/sumo_env.py will try to auto-detect it")

# Check sumolib can parse the net (just import, not full parse — that takes 30s)
try:
    import sumolib  # noqa
    _ok("sumolib import")
except ImportError:
    _fail("sumolib import", "pip install eclipse-sumo")


# ═════════════════════════════════════════════════════════════════════════════
# CHECK 4 — Model loads
# ═════════════════════════════════════════════════════════════════════════════
_section("4. Model loading")

MODEL_CANDIDATES = [
    os.path.join(ROOT, "results", "defense", "models_tgnn",
                 "ppo_kathmandu_parallel_final.zip"),
    os.path.join(ROOT, "results", "defense", "models_mlp",
                 "ppo_kathmandu_parallel_final.zip"),
    os.path.join(ROOT, "results", "models",
                 "ppo_kathmandu_parallel_final.zip"),
    os.path.join(ROOT, "results", "models",
                 "ppo_kathmandu_final.zip"),
]

loaded_model = None
loaded_path  = None

# custom_objects lets PPO.load reconstruct TGNN extractor with the correct
# architecture (use_layer_norm=False matches the saved defense zip weights).
_tgnn_custom = None
try:
    from models.tgnn_extractor import TGNFeatureExtractor as _TFE
    _tgnn_custom = {
        "features_extractor_class":  _TFE,
        "features_extractor_kwargs": {"use_layer_norm": False},
    }
except ImportError:
    pass

for candidate in MODEL_CANDIDATES:
    if not os.path.exists(candidate):
        continue
    label = os.path.relpath(candidate, ROOT)
    try:
        from stable_baselines3 import PPO
        # Try with TGNN custom objects first; fall back to plain load for MLP zips
        try:
            m = PPO.load(candidate, device="cpu",
                         custom_objects=_tgnn_custom or {})
        except Exception:
            m = PPO.load(candidate, device="cpu")
        obs_shape = m.observation_space.shape
        act_shape = m.action_space.nvec if hasattr(m.action_space, "nvec") else "?"
        _ok(label, f"obs={obs_shape}  act={act_shape}")
        if obs_shape != (5808,):
            _warn("Observation shape mismatch",
                  f"Got {obs_shape}, expected (5808,). "
                  "Model was trained with a different env config.")
        loaded_model = m
        loaded_path  = candidate
        break
    except Exception as e:
        _fail(label, str(e))

if loaded_model is None and _model_found:
    _fail("No model could be loaded", "Check the .zip files are not corrupt")


# ═════════════════════════════════════════════════════════════════════════════
# CHECK 5 — Environment reset (quick smoke test)
# ═════════════════════════════════════════════════════════════════════════════
_section("5. Environment smoke test  (starts SUMO briefly — ~20 s)")

try:
    from env.sumo_env import KathmanduTrafficEnv
    print("    Starting SUMO on port 55901…", end="", flush=True)
    t0 = time.time()
    env = KathmanduTrafficEnv(port=55901, max_steps=2)
    obs, info = env.reset(seed=0)
    elapsed = time.time() - t0
    print(f" done ({elapsed:.1f}s)")

    if obs.shape == (5808,):
        _ok("env.reset()", f"obs shape {obs.shape} — correct")
    else:
        _fail("obs shape", f"Got {obs.shape}, expected (5808,)")

    if (obs >= 0).all() and (obs <= 1).all():
        _ok("obs values in [0, 1]", f"min={obs.min():.3f}  max={obs.max():.3f}")
    else:
        _warn("obs out of [0,1] range",
              f"min={obs.min():.4f}  max={obs.max():.4f} — check normalisation")

    # One step
    import numpy as np
    action = np.zeros(env.n_tls, dtype=np.int64)
    obs2, reward, done, trunc, info2 = env.step(action)
    _ok("env.step()", f"reward={reward:.4f}  done={done}")
    env.close()

except Exception as e:
    print()
    _fail("env.reset() / env.step()", str(e))
    print("    Trying to kill any stale SUMO processes…")
    subprocess.run(["pkill", "-f", "sumo"], capture_output=True)


# ═════════════════════════════════════════════════════════════════════════════
# CHECK 6 — Network port free
# ═════════════════════════════════════════════════════════════════════════════
_section("6. Network ports")

import socket

for port, label in [(8888, "Web dashboard"), (8501, "Streamlit")]:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(1)
            result = s.connect_ex(("localhost", port))
        if result == 0:
            _warn(f"Port {port} ({label})", "Already in use — something is running on it")
        else:
            _ok(f"Port {port} ({label})", "free")
    except Exception:
        _ok(f"Port {port} ({label})", "free")


# ═════════════════════════════════════════════════════════════════════════════
# CHECK 7 — Stale SUMO processes
# ═════════════════════════════════════════════════════════════════════════════
_section("7. Stale processes")

try:
    import psutil
    sumo_procs = [p for p in psutil.process_iter(["pid", "name"])
                  if "sumo" in (p.info["name"] or "").lower()]
    if sumo_procs:
        _warn(f"{len(sumo_procs)} stale SUMO process(es) running",
              "Run: pkill -f sumo")
    else:
        _ok("No stale SUMO processes")
except ImportError:
    _warn("psutil not installed", "Can't check for stale SUMO processes — pip install psutil")


# ═════════════════════════════════════════════════════════════════════════════
# CHECK 8 — Quick model inference (if both model and env worked)
# ═════════════════════════════════════════════════════════════════════════════
_section("8. Model inference")

if loaded_model is not None:
    try:
        import numpy as np
        dummy_obs = np.random.rand(5808).astype(np.float32)
        action, _ = loaded_model.predict(dummy_obs, deterministic=False)
        _ok("model.predict(random_obs)",
            f"action shape={action.shape}  values={action[:4]}…")
        # Confirm stochastic
        action2, _ = loaded_model.predict(dummy_obs, deterministic=False)
        if not (action == action2).all():
            _ok("Stochastic rollout confirmed (actions differ between calls)")
        else:
            _warn("Actions identical on two stochastic calls",
                  "May indicate policy collapsed to deterministic output")
    except Exception as e:
        _fail("model.predict()", str(e))
else:
    _warn("Skipped — no model loaded")


# ═════════════════════════════════════════════════════════════════════════════
# SUMMARY
# ═════════════════════════════════════════════════════════════════════════════
print(f"\n{'═'*60}")
print(f"{_BOLD}SUMMARY{_RESET}")
print(f"{'─'*60}")

if not _failures and not _warnings:
    print(f"  {_GREEN}{_BOLD}ALL CHECKS PASSED ✓  You are ready for the defense.{_RESET}")
elif not _failures:
    print(f"  {_GREEN}No critical failures.{_RESET}  "
          f"{_YELLOW}{len(_warnings)} warning(s) — review above.{_RESET}")
else:
    print(f"  {_RED}{_BOLD}{len(_failures)} FAILURE(S) — fix before presenting:{_RESET}")
    for f in _failures:
        print(f"    {_RED}✗{_RESET}  {f}")
    if _warnings:
        print(f"\n  {_YELLOW}{len(_warnings)} warning(s):{_RESET}")
        for w in _warnings:
            print(f"    {_YELLOW}!{_RESET}  {w}")

print(f"\n{'─'*60}")
print("Quick demo launch:")
print("  source venv/bin/activate")
print("  python3 scripts/demo_web.py")
print(f"{'═'*60}\n")

sys.exit(0 if not _failures else 1)
