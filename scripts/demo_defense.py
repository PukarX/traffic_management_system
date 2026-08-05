"""
Self-contained mid-defense demonstration for the TGNN+PPO project.

Produces slide-ready figures in results/defense/ and runs a SHORT
MLP-vs-TGNN training comparison so the pipeline can be shown live:

    1. corridor_map.png   - the 12 connected signals + road edges
    2. obs_layout.png     - the new temporal observation (history x nodes x feats)
    3. action_mask.png    - the green-phase validity mask per signal
    4. ablation_*.png     - MLP vs TGNN reward comparison + baseline
    5. summary.txt        - printed narrative + per-policy stats

Usage:
    python3 scripts/demo_defense.py                     # full demo (~10-15 min)
    python3 scripts/demo_defense.py --steps 64          # quick smoke (~3 min)
    python3 scripts/demo_defense.py --skip-train        # figures only (~1 min)
"""

import argparse
import os
import subprocess
import sys
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import sumolib  # noqa: E402
from env.sumo_env import KathmanduTrafficEnv, CORRIDOR_TLS, DELTA_TIME, NET_FILE  # noqa: E402
from graph.road_graph import load_graph  # noqa: E402
from stable_baselines3 import PPO  # noqa: E402

DEFAULT_GRAPH = os.path.join(ROOT, "results/road_graph.json")

FEATURE_LABELS = ["queue", "wait", "count", "speed", "occ", "free",
                   "ph0", "ph1", "ph2", "ph3", "elG", "isG"]
POLICY_COLORS = {"mlp": "#d62728", "tgnn": "#2ca02c"}
N_PHASES = 4


def _moving_average(x, w=5):
    if len(x) < w:
        return x
    c = np.concatenate([x[:1], x, x[-1:]])
    k = np.ones(w) / w
    return np.convolve(c, k, mode="valid")[:len(x)]


def fig_corridor(out, graph_path=DEFAULT_GRAPH):
    graph = load_graph(graph_path)
    net = sumolib.net.readNet(NET_FILE, withConnections=True)
    tls_ids = graph.tls_ids

    pts = {}
    for t in tls_ids:
        node = net.getNode(t)
        pts[t] = np.asarray(node.getCoord())

    fig, ax = plt.subplots(figsize=(9, 8))
    edge_attr = graph.edge_attr
    node_tls_idx = [tls_ids.index(t) for t, _ in graph.node_lanes]

    drawn = set()
    for (f, t), attr in zip(graph.edge_index, edge_attr):
        if attr[0] <= 0:
            continue
        a, b = node_tls_idx[f], node_tls_idx[t]
        if a == b or (min(a, b), max(a, b)) in drawn:
            continue
        drawn.add((min(a, b), max(a, b)))
        ax.plot([pts[tls_ids[a]][0], pts[tls_ids[b]][0]],
                [pts[tls_ids[a]][1], pts[tls_ids[b]][1]],
                color="#7f7f7f", alpha=0.45, lw=1.2, zorder=1)

    cmap = plt.get_cmap("viridis")
    for i, t in enumerate(tls_ids):
        x, y = pts[t]
        ax.scatter(x, y, s=260, color=cmap(i / max(len(tls_ids) - 1, 1)),
                    edgecolors="k", linewidths=1.2, zorder=3)
        ax.annotate(str(i), (x, y), ha="center", va="center",
                     fontsize=9, zorder=4)
    ax.set_title(f"Controlled corridor: {len(tls_ids)} connected signals\n"
                 f"{len(drawn)} road-connected signal pairs, "
                 f"{len(graph.edge_index)} directed edges", fontsize=12)
    ax.set_xlabel("x (m)"); ax.set_ylabel("y (m)")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    path = os.path.join(out, "corridor_map.png")
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path, len(drawn)


def _collect_obs(env, steps=12):
    frames, mask = [], None
    obs, _ = env.reset(seed=1)
    frames.append(obs[:env.n_nodes * 12].reshape(env.n_nodes, 12))
    mask = obs[-env.n_tls * N_PHASES:]
    for _ in range(steps):
        acts = []
        for t in env.tls_ids:
            g = sorted(env._green_phases.get(t, set(range(N_PHASES))))
            acts.append(g[0] if g else 0)
        obs, *_ = env.step(np.asarray(acts))
        frames.append(obs[:env.n_nodes * 12].reshape(env.n_nodes, 12))
    return np.stack(frames), mask


def fig_obs(out, steps=12):
    env = KathmanduTrafficEnv(max_steps=20)
    frames, mask = _collect_obs(env, steps=steps)
    env.close()
    mean_frame = frames.mean(axis=0)

    fig, ax = plt.subplots(figsize=(11, 9))
    im = ax.imshow(mean_frame, aspect="auto", cmap="viridis", vmin=0, vmax=1)
    n_tls = env.n_tls
    yticks, ylabels = [], []
    for i in range(env.n_nodes):
        if i % env.lanes_per_tls == 0:
            yticks.append(i)
            ylabels.append(f"TLS {i // env.lanes_per_tls}")
    yticks.append(env.n_nodes - 1)
    ylabels.append("")
    ax.set_yticks(yticks); ax.set_yticklabels(ylabels)
    ax.set_xticks(range(12)); ax.set_xticklabels(FEATURE_LABELS, rotation=45)
    for k in range(env.lanes_per_tls - 1):
        ax.axhline(k + 0.5, color="w", lw=0.4, alpha=0.6)
    for k in range(1, n_tls):
        ax.axhline(k * env.lanes_per_tls - 0.5, color="w", lw=1.2)
    ax.set_title("Mean observation frame: 48 lane-group nodes x 12 features\n"
                 "(4 lane-groups per signal; right 6 features are the signal "
                 "phase encoding)", fontsize=11)
    fig.colorbar(im, ax=ax, shrink=0.8)
    fig.tight_layout()
    p1 = os.path.join(out, "obs_layout.png")
    fig.savefig(p1, dpi=150)
    plt.close(fig)

    fig2, ax2 = plt.subplots(figsize=(9, 6))
    im2 = ax2.imshow(mask.reshape(n_tls, N_PHASES), aspect="auto",
                      cmap="RdYlGn", vmin=0, vmax=1)
    ax2.set_yticks(range(n_tls))
    ax2.set_yticklabels([f"TLS {i}" for i in range(n_tls)])
    ax2.set_xticks(range(N_PHASES))
    ax2.set_xticklabels([f"phase {i}" for i in range(N_PHASES)])
    ax2.set_title("Green-phase validity mask (1 = switchable green phase, "
                   "0 = yellow/all-red, blocked by the env guard)")
    fig2.colorbar(im2, ax=ax2, shrink=0.8)
    fig2.tight_layout()
    p2 = os.path.join(out, "action_mask.png")
    fig2.savefig(p2, dpi=150)
    plt.close(fig2)
    return p1, p2


def fixed_green_baseline(env, steps):
    green = {}
    for t in env.tls_ids:
        prog = env._green_phases.get(t)
        gs = sorted(prog) if prog else [0]
        green[t] = gs

    total = 0.0
    obs, _ = env.reset(seed=1)
    for s in range(steps):
        acts = []
        for i, t in enumerate(env.tls_ids):
            gs = green[t]
            k = (s // (30 // DELTA_TIME) + i) % len(gs)
            acts.append(gs[k])
        obs, r, *_ = env.step(np.asarray(acts))
        total += r
    env.close()
    return total / max(steps, 1)


def _run_training(features, steps, out_dir, graph_path, max_steps, seed=7):
    """Run train_parallel.py as a subprocess and return the model path."""
    model_dir = os.path.join(out_dir, f"models_{features}")
    mon_dir = os.path.join(out_dir, f"mon_{features}")
    os.makedirs(model_dir, exist_ok=True)
    os.makedirs(mon_dir, exist_ok=True)

    cmd = [
        sys.executable, os.path.join(ROOT, "scripts/train_parallel.py"),
        "--n-workers", "1",
        "--n-steps", str(min(steps, 256)),
        "--total-timesteps", str(steps),
        "--features", features,
        "--graph-path", graph_path,
        "--device", "cpu",
        "--seed", str(seed),
        "--save-dir", model_dir,
        "--monitor-dir", mon_dir,
    ]
    print(f"  running: {' '.join(cmd)}")
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    print(proc.stdout[-600:] if proc.stdout else "", end="")
    if proc.returncode != 0:
        print(f"  TRAINING FAILED ({features}):", proc.stderr[-500:])
        return None

    # find the saved model
    candidates = [f for f in os.listdir(model_dir) if f.endswith(".zip")]
    if not candidates:
        print(f"  no model zip found in {model_dir}")
        return None
    return os.path.join(model_dir, candidates[0])


def eval_model(model_path, env, n_episodes=3):
    """Run deterministic evaluation and return list of episode rewards."""
    model = PPO.load(model_path)
    rewards = []
    for _ in range(n_episodes):
        obs, _ = env.reset(seed=np.random.randint(0, 9999))
        ep_r = 0.0
        for _ in range(env.max_steps):
            act, _ = model.predict(obs, deterministic=True)
            obs, r, term, trunc, _ = env.step(act)
            ep_r += r
            if term or trunc:
                break
        rewards.append(ep_r)
    return rewards


def _read_monitor_csv(path):
    """Read SB3 Monitor CSV and return (timesteps, per_step_rewards)."""
    if not os.path.exists(path):
        return None, None
    df = pd.read_csv(path)
    df.columns = [c.strip() for c in df.columns]
    df = df[df["r"].notna()]
    if df.empty:
        return None, None
    return df["t"].to_numpy(), (df["r"] / df["l"]).to_numpy()


def fig_ablation(out, results, baseline, steps):
    """Plot per-episode mean reward curves from monitor CSVs,
    plus a horizontal baseline reference line."""
    fig, ax = plt.subplots(figsize=(10, 6))
    for feats, (csv_path, mean_r) in results.items():
        t, per_step = _read_monitor_csv(csv_path)
        if t is None or per_step is None:
            # no time-series data; just show final eval point
            if not np.isnan(mean_r):
                ax.bar(feats, mean_r / steps, color=POLICY_COLORS.get(feats, "gray"),
                       label=feats, alpha=0.7)
            continue
        color = POLICY_COLORS.get(feats, "gray")
        ax.plot(t, per_step, "o-", color=color, alpha=0.4, ms=3,
                label=f"{feats} (per-episode)")
        ax.plot(t, _moving_average(per_step, 3), color=color, lw=2.5,
                label=f"{feats} (smoothed)")
    ax.axhline(baseline, color="#8a8a8a", ls="--", lw=2,
                label=f"fixed-green baseline ({baseline:.4f}/step)")
    ax.set_title(f"Short training comparison: MLP vs TGNN on identical "
                 f"observations\n({steps} steps, ~{max(1, steps // 200)}-step episodes)")
    ax.set_xlabel("training timestep"); ax.set_ylabel("mean reward per step")
    ax.legend(); ax.grid(alpha=0.3)
    fig.tight_layout()
    path = os.path.join(out, "ablation_mlp_vs_tgnn.png")
    fig.savefig(path, dpi=150)
    plt.close(fig)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=700,
                     help="training steps per policy")
    ap.add_argument("--eval-steps", type=int, default=150,
                     help="baseline evaluation steps")
    ap.add_argument("--episode", type=int, default=200,
                     help="episode length (sim steps per episode)")
    ap.add_argument("--out", default=os.path.join(ROOT, "results/defense"))
    ap.add_argument("--graph-path", default=DEFAULT_GRAPH)
    ap.add_argument("--skip-train", action="store_true",
                     help="figures + baseline only, no training")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    print("=" * 72)
    print("Mid-defense demo — TGNN+PPO smart traffic control (Kathmandu)")
    print("=" * 72)

    # 1. corridor map
    t0 = time.time()
    print("\n[1/4] corridor topology figure ...")
    p1, n_pairs = fig_corridor(args.out, args.graph_path)
    print(f"  {p1}  ({n_pairs} road-connected pairs)  [{time.time()-t0:.0f}s]")

    # 2. observation layout
    t0 = time.time()
    print("\n[2/4] observation layout + action mask (short SUMO run) ...")
    p2, p3 = fig_obs(args.out, steps=12)
    print(f"  {p2}\n  {p3}  [{time.time()-t0:.0f}s]")

    # 3. baseline reference (fixed-green)
    t0 = time.time()
    print("\n[3/4] fixed-green baseline ...")
    env = KathmanduTrafficEnv(max_steps=args.episode)
    baseline = fixed_green_baseline(env, args.eval_steps)
    print(f"  mean reward/step = {baseline:.4f}  [{time.time()-t0:.0f}s]")

    results = {}
    if not args.skip_train:
        for feats in ("mlp", "tgnn"):
            t0 = time.time()
            print(f"\n[4/4] training: {feats} ({args.steps} steps) ...")
            model_path = _run_training(
                feats, args.steps, args.out, args.graph_path,
                max_steps=args.episode)
            mon_dir = os.path.join(args.out, f"mon_{feats}")
            csv_path = os.path.join(mon_dir, f"monitor_{feats}.csv")
            if model_path is None:
                print(f"  {feats} training failed, skipping")
                results[feats] = (csv_path, float("nan"))
                continue
            print(f"  model saved: {model_path}")

            # evaluate
            eval_env = KathmanduTrafficEnv(max_steps=args.episode)
            ep_rewards = eval_model(model_path, eval_env, n_episodes=3)
            mean_r = float(np.mean(ep_rewards)) if ep_rewards else float("nan")
            print(f"  {feats}: mean ep reward = {mean_r:.2f} "
                  f"[{time.time()-t0:.0f}s]")
            results[feats] = (csv_path, mean_r)

        # ablation figure
        has_curves = any(
            _read_monitor_csv(r[0])[0] is not None for r in results.values()
        )
        if has_curves or any(not np.isnan(r[1]) for r in results.values()):
            p4 = fig_ablation(args.out, results, baseline, args.steps)
            print(f"  {p4}")

    # summary
    lines = [
        "=" * 72,
        "DEMO SUMMARY",
        "=" * 72,
        f"Corridor: {len(CORRIDOR_TLS)} connected signals, {n_pairs} road "
        f"pairs, graph in results/road_graph.json",
        f"Observation: 12 features/node x 48 nodes x 10-step history + "
        f"48-dim green-phase mask = 5808 dims",
        f"Fixed-green baseline mean reward/step: {baseline:.4f}",
    ]
    for feats, (csv_path, mean_r) in results.items():
        mr = float(mean_r) if not isinstance(mean_r, str) else mean_r
        if isinstance(mr, float) and not np.isnan(mr):
            lines.append(f"{feats}: mean ep reward = {mr:.2f}")
        else:
            lines.append(f"{feats}: evaluation failed or no episodes")
    lines.append("Figures written to: " + args.out)
    print("\n" + "\n".join(lines))
    with open(os.path.join(args.out, "summary.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()