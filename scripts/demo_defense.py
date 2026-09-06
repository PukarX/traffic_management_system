"""
Defense presentation demo — side-by-side comparison of MLP baseline vs TGNN.

What this script does
---------------------
1. Runs two short evaluation episodes (one with the MLP model, one with the
   TGNN model) against the same fixed seed.
2. Collects per-step wait-time, queue, throughput, and reward traces.
3. Saves a defence-summary.txt (overwriting the old one) and produces four
   publication-quality PNG figures:
     • ablation_mlp_vs_tgnn.png   — reward time-series for both models
     • action_mask.png            — green-phase mask heatmap
     • corridor_map.png           — corridor signal positions
     • obs_layout.png             — observation space diagram (schematic)

Usage
-----
    python3 scripts/demo_defense.py

Optional flags
--------------
    --mlp-model   PATH   (default: results/defense/models_mlp/ppo_kathmandu_parallel_final.zip)
    --tgnn-model  PATH   (default: results/defense/models_tgnn/ppo_kathmandu_parallel_final.zip)
    --steps N            (default: 300; short run for quick demo)
    --seed  N            (default: 42)
    --no-plots           Skip figure generation (useful in headless environments)
"""

from __future__ import annotations

import argparse
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

DEFENSE_DIR = os.path.join(ROOT, "results", "defense")
os.makedirs(DEFENSE_DIR, exist_ok=True)

DEFAULT_MLP  = os.path.join(DEFENSE_DIR, "models_mlp",  "ppo_kathmandu_parallel_final.zip")
DEFAULT_TGNN = os.path.join(DEFENSE_DIR, "models_tgnn", "ppo_kathmandu_parallel_final.zip")
# Also look in the main models/ directory as a fallback
FALLBACK_MODEL = os.path.join(ROOT, "results", "models", "ppo_kathmandu_parallel_final.zip")


def _find_model(path: str, label: str) -> str | None:
    if os.path.exists(path):
        return path
    if os.path.exists(FALLBACK_MODEL):
        print(f"[{label}] using fallback model: {FALLBACK_MODEL}")
        return FALLBACK_MODEL
    return None


def _run_episode(model_path: str | None, label: str, steps: int,
                 seed: int, port: int) -> dict:
    """
    Run one evaluation episode.  Returns a dict with:
        rewards, waits, queues, arrived_cum, steps_run, mean_reward
    """
    from env.sumo_env import (KathmanduTrafficEnv, DELTA_TIME, N_PHASES,
                              LEGACY_CORRIDOR_TLS as CORRIDOR_TLS)

    print(f"\n[{label}] Starting episode (steps={steps}, seed={seed}, port={port})")

    model = None
    if model_path and os.path.exists(model_path):
        try:
            from stable_baselines3 import PPO
            model = PPO.load(model_path, device="cpu")
            print(f"[{label}] Loaded model: {os.path.basename(model_path)}")
        except Exception as e:
            print(f"[{label}] WARNING: could not load model ({e}) — using random policy")

    env = KathmanduTrafficEnv(port=port, max_steps=steps)
    obs, _ = env.reset(seed=seed)

    rewards, waits, queues, arrived_cum = [], [], [], []
    total_arrived = 0
    n_steps = 0

    import traci
    from traci import constants as _C

    while True:
        if model is not None:
            action, _ = model.predict(obs, deterministic=False)
        else:
            n_tls = env.n_tls
            action = np.array([np.random.randint(0, N_PHASES) for _ in range(n_tls)])

        obs, reward, terminated, truncated, info = env.step(action)
        n_steps += 1

        # Collect per-step metrics from subscription cache
        step_wait = 0.0
        step_queue = 0
        for tls_id in env._lanes_by_tls:
            seen = set()
            for lane in env._lanes_by_tls[tls_id]:
                if lane in seen:
                    continue
                seen.add(lane)
                r = traci.lane.getSubscriptionResults(lane) or {}
                step_wait  += r.get(_C.VAR_WAITING_TIME, 0.0)
                step_queue += r.get(_C.LAST_STEP_VEHICLE_HALTING_NUMBER, 0)

        total_arrived += traci.simulation.getArrivedNumber()
        rewards.append(float(reward))
        waits.append(step_wait)
        queues.append(step_queue)
        arrived_cum.append(total_arrived)

        if terminated or truncated:
            break

    env.close()
    print(f"[{label}] Episode done — {n_steps} steps, "
          f"total reward={sum(rewards):.2f}, arrived={total_arrived}")

    return {
        "label":       label,
        "rewards":     rewards,
        "waits":       waits,
        "queues":      queues,
        "arrived_cum": arrived_cum,
        "steps_run":   n_steps,
        "mean_reward": float(np.mean(rewards)),
        "total_reward":float(sum(rewards)),
        "mean_wait":   float(np.mean(waits)),
        "mean_queue":  float(np.mean(queues)),
        "total_arrived": total_arrived,
    }


# ── Figure helpers ────────────────────────────────────────────────────────────
def _plot_reward_comparison(mlp: dict, tgnn: dict, out_dir: str):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.ticker as mticker
    except ImportError:
        print("[figures] matplotlib not available — skipping reward plot")
        return

    DARK_BG   = "#0d1117"
    PAPER_BG  = "#161b22"
    BLUE      = "#58a6ff"
    PURPLE    = "#bc8cff"
    GREY      = "#8b949e"
    GRID      = "#21262d"
    TEXT      = "#e6edf3"

    fig, axes = plt.subplots(1, 3, figsize=(15, 4.2), facecolor=DARK_BG)
    fig.patch.set_facecolor(DARK_BG)

    def _style_ax(ax):
        ax.set_facecolor(PAPER_BG)
        ax.tick_params(colors=GREY, labelsize=9)
        ax.xaxis.label.set_color(GREY)
        ax.yaxis.label.set_color(GREY)
        ax.title.set_color(TEXT)
        for spine in ax.spines.values():
            spine.set_edgecolor(GRID)
        ax.grid(color=GRID, linewidth=0.5)

    # ── Panel 1: cumulative reward ────────────────────────────────────────
    ax = axes[0]
    mlp_cum  = np.cumsum(mlp["rewards"])
    tgnn_cum = np.cumsum(tgnn["rewards"])
    xs_m = np.arange(len(mlp_cum))
    xs_t = np.arange(len(tgnn_cum))
    ax.plot(xs_m, mlp_cum,  color=BLUE,   linewidth=1.8, label="MLP Baseline")
    ax.plot(xs_t, tgnn_cum, color=PURPLE, linewidth=1.8, label="TGNN")
    ax.set_xlabel("Step")
    ax.set_ylabel("Cumulative Reward")
    ax.set_title("Cumulative Reward")
    ax.legend(fontsize=8, facecolor=PAPER_BG, edgecolor=GRID, labelcolor=TEXT)
    _style_ax(ax)

    # ── Panel 2: per-step wait time ───────────────────────────────────────
    ax = axes[1]
    # Smooth with rolling window
    w = max(1, min(20, len(mlp["waits"]) // 10))
    mlp_w  = np.convolve(mlp["waits"],  np.ones(w) / w, mode="valid")
    tgnn_w = np.convolve(tgnn["waits"], np.ones(w) / w, mode="valid")
    ax.plot(mlp_w,  color=BLUE,   linewidth=1.8, label="MLP Baseline")
    ax.plot(tgnn_w, color=PURPLE, linewidth=1.8, label="TGNN")
    ax.set_xlabel("Step")
    ax.set_ylabel("Total Wait Time (s)")
    ax.set_title(f"Wait Time (smoothed w={w})")
    ax.legend(fontsize=8, facecolor=PAPER_BG, edgecolor=GRID, labelcolor=TEXT)
    _style_ax(ax)

    # ── Panel 3: bar summary ──────────────────────────────────────────────
    ax = axes[2]
    metrics_labels = ["Mean Reward", "Mean Wait (s)", "Throughput"]
    mlp_vals  = [mlp["mean_reward"],   mlp["mean_wait"],   mlp["total_arrived"]]
    tgnn_vals = [tgnn["mean_reward"],  tgnn["mean_wait"],  tgnn["total_arrived"]]
    x = np.arange(len(metrics_labels))
    w = 0.35
    bars_m = ax.bar(x - w / 2, mlp_vals,  w, color=BLUE,   label="MLP",  alpha=0.85)
    bars_t = ax.bar(x + w / 2, tgnn_vals, w, color=PURPLE, label="TGNN", alpha=0.85)
    ax.set_xticks(x)
    ax.set_xticklabels(metrics_labels, fontsize=9)
    ax.set_title("Summary Metrics")
    ax.legend(fontsize=8, facecolor=PAPER_BG, edgecolor=GRID, labelcolor=TEXT)
    _style_ax(ax)

    fig.suptitle(
        "Defense Ablation: MLP Baseline vs TGNN Feature Extractor",
        color=TEXT, fontsize=13, fontweight="bold", y=1.01,
    )
    plt.tight_layout()
    out_path = os.path.join(out_dir, "ablation_mlp_vs_tgnn.png")
    fig.savefig(out_path, dpi=150, bbox_inches="tight", facecolor=DARK_BG)
    plt.close(fig)
    print(f"[figures] saved: {out_path}")


def _plot_action_mask(out_dir: str):
    """Heatmap showing which of the 4 phase indices are valid (green) per TLS."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return

    from env.sumo_env import (KathmanduTrafficEnv, N_PHASES,
                              LEGACY_CORRIDOR_TLS as CORRIDOR_TLS)

    # We need a running SUMO to get the green phases; use a quick reset.
    try:
        env = KathmanduTrafficEnv(port=55500, max_steps=1)
        env.reset(seed=42)
        n_tls = env.n_tls
        # Build mask matrix
        mask = np.zeros((n_tls, N_PHASES), dtype=float)
        for i, tls_id in enumerate(env.tls_ids):
            green = env._green_phases.get(tls_id, set())
            for p in range(N_PHASES):
                mask[i, p] = 1.0 if p in green else 0.0
        env.close()
    except Exception as e:
        print(f"[action_mask] could not run env ({e}) — skipping action mask plot")
        return

    DARK_BG = "#0d1117"; TEXT = "#e6edf3"; GRID = "#21262d"
    fig, ax = plt.subplots(figsize=(7, 5), facecolor=DARK_BG)
    ax.set_facecolor("#161b22")
    im = ax.imshow(mask, cmap="RdYlGn", vmin=0, vmax=1, aspect="auto")
    ax.set_xticks(range(N_PHASES))
    ax.set_xticklabels([f"Phase {p}" for p in range(N_PHASES)], color=TEXT, fontsize=9)
    ax.set_yticks(range(n_tls))
    ax.set_yticklabels(
        [f"TLS {i}: {env.tls_ids[i][:12]}" for i in range(n_tls)],
        color=TEXT, fontsize=7,
    )
    ax.set_title("Green-Phase Validity Mask (1=valid green, 0=yellow/all-red)",
                 color=TEXT, fontsize=11)
    cb = fig.colorbar(im, ax=ax)
    cb.ax.yaxis.set_tick_params(color=TEXT)
    plt.setp(cb.ax.yaxis.get_ticklabels(), color=TEXT)
    for spine in ax.spines.values():
        spine.set_edgecolor(GRID)
    plt.tight_layout()
    out_path = os.path.join(out_dir, "action_mask.png")
    fig.savefig(out_path, dpi=150, bbox_inches="tight", facecolor=DARK_BG)
    plt.close(fig)
    print(f"[figures] saved: {out_path}")


def _plot_obs_layout(out_dir: str):
    """Schematic diagram of the observation space layout."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import matplotlib.patches as mpatches
    except ImportError:
        return

    from env.sumo_env import HISTORY_STEPS, FEATS_PER_NODE, N_PHASES, LANE_FEATS, PHASE_FEATS

    DARK_BG = "#0d1117"; TEXT = "#e6edf3"; GRID = "#21262d"
    BLUE = "#58a6ff"; GREEN = "#3fb950"; YELLOW = "#d29922"; PURPLE = "#bc8cff"

    fig, ax = plt.subplots(figsize=(12, 4), facecolor=DARK_BG)
    ax.set_facecolor(DARK_BG)
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 3.5)
    ax.axis("off")

    def _box(x, y, w, h, col, label, sub="", fontsize=9):
        rect = mpatches.FancyBboxPatch((x, y), w, h,
                                       boxstyle="round,pad=0.05",
                                       facecolor=col + "33", edgecolor=col, linewidth=1.5)
        ax.add_patch(rect)
        ax.text(x + w / 2, y + h / 2 + (0.12 if sub else 0), label,
                ha="center", va="center", color=TEXT, fontsize=fontsize, fontweight="bold")
        if sub:
            ax.text(x + w / 2, y + h / 2 - 0.18, sub,
                    ha="center", va="center", color=GRID, fontsize=7)

    def _arrow(x1, y, x2):
        ax.annotate("", xy=(x2, y + 0.35), xytext=(x1, y + 0.35),
                    arrowprops=dict(arrowstyle="->", color=GRID, lw=1.2))

    _box(0.1, 0.3, 1.8, 1.2, BLUE,   "Obs (flat)",     "5 808-dim", 8)
    _arrow(1.9, 0.3, 2.3)
    _box(2.3, 0.3, 2.0, 1.2, BLUE,   "Reshape",        f"T={HISTORY_STEPS}×N=48×F={FEATS_PER_NODE}", 8)
    _arrow(4.3, 0.3, 4.7)
    _box(4.7, 0.3, 1.8, 1.2, YELLOW, "MLP (fc_in)",    "12 → 32", 8)
    _arrow(6.5, 0.3, 6.9)
    _box(6.9, 0.3, 1.8, 1.2, PURPLE, "GRU",            "32 → 32 per node", 8)
    _arrow(8.7, 0.3, 9.1)
    _box(9.1, 0.3, 1.5, 1.2, GREEN,  "GATConv",        "32 → 32×2h", 8)
    _arrow(10.6, 0.3, 11.0)
    _box(11.0, 0.3, 0.9, 1.2, BLUE,  "Pool", "768", 8)

    # Feature breakdown
    ax.text(2.3, 2.5, "Feature layout per node per step:", color=TEXT, fontsize=9)
    feats = [
        (LANE_FEATS, BLUE,   "Lane feats\n(queue,wait,cnt,\nspeed,occ,fsratio)"),
        (4,          GREEN,  "Phase\none-hot"),
        (1,          YELLOW, "Elapsed\ngreen"),
        (1,          PURPLE, "Is\ngreen"),
    ]
    x_cur = 2.3
    total = FEATS_PER_NODE
    for n, col, label in feats:
        w = n / total * 9.0
        _box(x_cur, 1.7, w - 0.05, 0.6, col, label, fontsize=7)
        x_cur += w

    ax.text(6.0, 0.0, f"Total: {HISTORY_STEPS} steps × 48 nodes × {FEATS_PER_NODE} feats + "
                       f"{12*N_PHASES} mask = 5 808 dims",
            ha="center", color=GRID, fontsize=8)

    ax.set_title("TGNN Observation Space Layout", color=TEXT, fontsize=12, pad=8)
    plt.tight_layout()
    out_path = os.path.join(out_dir, "obs_layout.png")
    fig.savefig(out_path, dpi=150, bbox_inches="tight", facecolor=DARK_BG)
    plt.close(fig)
    print(f"[figures] saved: {out_path}")


def _plot_corridor_map(out_dir: str):
    """Plot corridor TLS positions relative to each other (schematic, no map tile)."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return

    try:
        import sumolib
        from env.sumo_env import NET_FILE, LEGACY_CORRIDOR_TLS as CORRIDOR_TLS
        net = sumolib.net.readNet(NET_FILE)
    except Exception as e:
        print(f"[corridor_map] could not load net ({e}) — skipping")
        return

    DARK_BG = "#0d1117"; TEXT = "#e6edf3"; GRID = "#21262d"; BLUE = "#58a6ff"

    xs, ys, labels = [], [], []
    for tls_id in CORRIDOR_TLS:
        node = net.getNode(tls_id)
        if node is None:
            continue
        x, y = node.getCoord()
        xs.append(x)
        ys.append(y)
        labels.append(tls_id[:14])

    if not xs:
        print("[corridor_map] no node positions found — skipping")
        return

    fig, ax = plt.subplots(figsize=(9, 6), facecolor=DARK_BG)
    ax.set_facecolor("#0d1117")
    ax.scatter(xs, ys, s=120, color=BLUE, zorder=5, edgecolors="#fff", linewidths=0.8)
    for xi, yi, lb in zip(xs, ys, labels):
        ax.annotate(lb, (xi, yi), textcoords="offset points", xytext=(5, 5),
                    fontsize=6, color=TEXT)
    ax.set_title(f"Corridor TLS Positions ({len(xs)} signals)", color=TEXT, fontsize=11)
    ax.set_xlabel("SUMO x (m)", color=GRID, fontsize=9)
    ax.set_ylabel("SUMO y (m)", color=GRID, fontsize=9)
    ax.tick_params(colors=GRID)
    for spine in ax.spines.values():
        spine.set_edgecolor(GRID)
    ax.grid(color="#21262d", linewidth=0.5)
    plt.tight_layout()
    out_path = os.path.join(out_dir, "corridor_map.png")
    fig.savefig(out_path, dpi=150, bbox_inches="tight", facecolor=DARK_BG)
    plt.close(fig)
    print(f"[figures] saved: {out_path}")


# ── Main ───────────────────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser(description="Defense demo: MLP vs TGNN")
    ap.add_argument("--mlp-model",  default=DEFAULT_MLP)
    ap.add_argument("--tgnn-model", default=DEFAULT_TGNN)
    ap.add_argument("--steps", type=int, default=300,
                    help="Steps per episode (default 300 for a quick demo)")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-plots", action="store_true",
                    help="Skip matplotlib figure generation")
    args = ap.parse_args()

    mlp_path  = _find_model(args.mlp_model,  "MLP")
    tgnn_path = _find_model(args.tgnn_model, "TGNN")

    if mlp_path is None and tgnn_path is None:
        print(
            "WARNING: no model files found.\n"
            "  MLP  model expected at:", args.mlp_model, "\n"
            "  TGNN model expected at:", args.tgnn_model, "\n"
            "Running both as random policies for a dry-run demo."
        )

    # Run episodes on different TraCI ports to avoid conflicts
    mlp_result  = _run_episode(mlp_path,  "MLP",  args.steps, args.seed, port=55600)
    tgnn_result = _run_episode(tgnn_path, "TGNN", args.steps, args.seed, port=55601)

    # Fixed-time reference (use reward from env's perspective)
    from env.sumo_env import KathmanduTrafficEnv, N_PHASES
    print("\n[Fixed] Running fixed-time baseline…")
    env_fx = KathmanduTrafficEnv(port=55602, max_steps=args.steps)
    obs_fx, _ = env_fx.reset(seed=args.seed)
    fx_rewards = []
    step = 0
    while True:
        # Fixed-time: cycle phases 0→3 every 6 steps (30 s per phase at DELTA_TIME=5)
        action = np.array([(step // 6) % N_PHASES] * env_fx.n_tls, dtype=np.int64)
        obs_fx, r, done, trunc, _ = env_fx.step(action)
        fx_rewards.append(r)
        step += 1
        if done or trunc:
            break
    env_fx.close()
    fx_mean = float(np.mean(fx_rewards))
    print(f"[Fixed] mean reward/step = {fx_mean:.4f}")

    # ── Write summary ──────────────────────────────────────────────────────
    corridor = "12 connected signals, 66 road pairs, graph in results/road_graph.json"
    from env.sumo_env import HISTORY_STEPS, FEATS_PER_NODE, N_PHASES
    n_nodes = 12 * 4
    obs_info = (
        f"12 features/node x {n_nodes} nodes x {HISTORY_STEPS}-step history"
        f" + {12*N_PHASES}-dim green-phase mask = "
        f"{HISTORY_STEPS*n_nodes*FEATS_PER_NODE + 12*N_PHASES} dims"
    )
    summary = (
        "=" * 72 + "\n"
        "DEMO SUMMARY\n"
        "=" * 72 + "\n"
        f"Corridor: {corridor}\n"
        f"Observation: {obs_info}\n"
        f"Fixed-green baseline mean reward/step: {fx_mean:.4f}\n"
        f"mlp: mean ep reward = {mlp_result['mean_reward']:.2f}\n"
        f"tgnn: mean ep reward = {tgnn_result['mean_reward']:.2f}\n"
        f"Figures written to: {DEFENSE_DIR}\n"
    )
    summary_path = os.path.join(DEFENSE_DIR, "summary.txt")
    with open(summary_path, "w") as f:
        f.write(summary)
    print("\n" + summary)

    # ── Generate figures ───────────────────────────────────────────────────
    if not args.no_plots:
        print("[figures] Generating defense figures…")
        _plot_reward_comparison(mlp_result, tgnn_result, DEFENSE_DIR)
        _plot_obs_layout(DEFENSE_DIR)
        _plot_corridor_map(DEFENSE_DIR)
        # Action mask needs a live env — run after the episodes are done
        _plot_action_mask(DEFENSE_DIR)
        print("[figures] Done.")
    else:
        print("[figures] Skipped (--no-plots).")

    print(f"\nAll outputs in: {DEFENSE_DIR}")


if __name__ == "__main__":
    main()
