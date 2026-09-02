"""
generate_diagrams.py
====================
Generates all academic diagrams needed for FINAL_FYP_REPORT_PUKAR_CHALISE_FINAL.docx
Outputs to results/diagrams/

Diagrams produced:
  fig_system_arch.png       — System Architecture
  fig_tgnn_arch.png         — GRU+GAT TGNN Architecture
  fig_rl_loop.png           — RL State-Action-Reward Loop
  fig_training_pipeline.png — Training Pipeline
  fig_eval_pipeline.png     — Evaluation Pipeline
  fig_dfd0.png              — DFD Level 0
  fig_dfd1.png              — DFD Level 1
  fig_usecase.png           — Use-Case Diagram
  fig_activity.png          — Activity Diagram
  fig_sequence.png          — Sequence Diagram
  fig_class.png             — Class Diagram
  fig_learning_curve.png    — Learning Curve (from learning_curve.json)
"""

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.patheffects as pe
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
import numpy as np

ROOT   = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTDIR = os.path.join(ROOT, "results", "diagrams")
os.makedirs(OUTDIR, exist_ok=True)

# ── Shared style ─────────────────────────────────────────────────────────────
FONT_FAMILY = "DejaVu Sans"
plt.rcParams.update({
    "font.family": FONT_FAMILY,
    "font.size": 10,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.spines.left": False,
    "axes.spines.bottom": False,
})

C_BLUE   = "#1D4ED8"
C_LBLUE  = "#DBEAFE"
C_GREEN  = "#15803D"
C_LGREEN = "#DCFCE7"
C_ORANGE = "#C2410C"
C_LORAN  = "#FFEDD5"
C_PURPLE = "#7C3AED"
C_LPURP  = "#EDE9FE"
C_GRAY   = "#374151"
C_LGRAY  = "#F3F4F6"
C_RED    = "#B91C1C"
C_LRED   = "#FEE2E2"
C_TEAL   = "#0F766E"
C_LTEAL  = "#CCFBF1"
C_BLACK  = "#111827"
ARROW_KW = dict(arrowstyle="-|>", color=C_GRAY, lw=1.5,
                mutation_scale=14, connectionstyle="arc3,rad=0.0")


def box(ax, x, y, w, h, label, sublabel=None,
        fc=C_LBLUE, ec=C_BLUE, fontsize=9, pad=0.02):
    """Draw a rounded rectangle with centred label."""
    rect = FancyBboxPatch((x - w/2, y - h/2), w, h,
                          boxstyle=f"round,pad={pad}",
                          linewidth=1.4, edgecolor=ec, facecolor=fc)
    ax.add_patch(rect)
    if sublabel:
        ax.text(x, y + h*0.12, label, ha="center", va="center",
                fontsize=fontsize, fontweight="bold", color=C_BLACK, wrap=True)
        ax.text(x, y - h*0.22, sublabel, ha="center", va="center",
                fontsize=fontsize - 1.5, color=C_GRAY, style="italic", wrap=True)
    else:
        ax.text(x, y, label, ha="center", va="center",
                fontsize=fontsize, fontweight="bold", color=C_BLACK,
                multialignment="center", wrap=True)


def arrow(ax, x0, y0, x1, y1, label="", color=C_GRAY, lw=1.5, rad=0.0):
    ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                arrowprops=dict(arrowstyle="-|>", color=color, lw=lw,
                                mutation_scale=12,
                                connectionstyle=f"arc3,rad={rad}"))
    if label:
        mx, my = (x0+x1)/2, (y0+y1)/2
        ax.text(mx + 0.02, my, label, ha="left", va="center",
                fontsize=8, color=color)


def save(fig, name):
    path = os.path.join(OUTDIR, name)
    fig.savefig(path, dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"  Saved: {path}")


# ─────────────────────────────────────────────────────────────────────────────
# 1. SYSTEM ARCHITECTURE
# ─────────────────────────────────────────────────────────────────────────────
def fig_system_arch():
    fig, ax = plt.subplots(figsize=(7, 11))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Figure 4.1  System Architecture\n"
                 "Smart Traffic Signal Control using TGNN + Centralised PPO",
                 fontsize=11, fontweight="bold", pad=10)

    # column layout: single column, stacked boxes
    cx = 0.50
    boxes = [
        # (y,   label,                    sublabel,                   fc,      ec)
        (0.94, "OpenStreetMap / SUMO\nNetwork File",     "kathmandu.net.xml · 46 286 OSM nodes",   C_LTEAL,  C_TEAL),
        (0.84, "Synthetic Route\nGeneration",            "generate_routes.py · demand file",       C_LGRAY,  C_GRAY),
        (0.74, "SUMO Microsimulation",                   "TraCI · Δt = 5 s per action step",       C_LBLUE,  C_BLUE),
        (0.64, "Traffic State Observation",              "48-node × 10-step × 12-feat → 5 808-dim", C_LBLUE, C_BLUE),
        (0.54, "Road Graph",                             "48 nodes · 588 directed edges (static)", C_LGREEN, C_GREEN),
        (0.44, "GRU Temporal Encoder",                   "T=10 steps · hidden=32",                 C_LPURP,  C_PURPLE),
        (0.36, "GAT Spatial Encoder",                    "GATConv(32 → 32, heads=2)",               C_LPURP,  C_PURPLE),
        (0.28, "768-dim Feature Vector",                 "n_tls × (hidden × gat_heads) = 12×64",   C_LORAN,  C_ORANGE),
        (0.20, "Centralised PPO Policy",                 "Stable-Baselines3 · MlpPolicy",          C_LRED,   C_RED),
        (0.12, "MultiDiscrete([4] × 12)\nActions",      "One phase index per traffic signal",      C_LRED,   C_RED),
        (0.04, "SUMO TraCI · Reward Signal",             "R = −wait/1000 − queue/100 + arr×0.5 + spd×0.2", C_LBLUE, C_BLUE),
    ]

    for (y, lbl, sub, fc, ec) in boxes:
        box(ax, cx, y, 0.72, 0.075, lbl, sub, fc=fc, ec=ec, fontsize=8.5)

    # arrows between boxes
    for i in range(len(boxes) - 1):
        y_top = boxes[i][0] - 0.075/2
        y_bot = boxes[i+1][0] + 0.075/2
        arrow(ax, cx, y_top, cx, y_bot)

    # back-arrow: reward → SUMO (right side loop)
    ax.annotate("", xy=(0.82, 0.74), xytext=(0.82, 0.04),
                arrowprops=dict(arrowstyle="-|>", color=C_GRAY, lw=1.2,
                                mutation_scale=10,
                                connectionstyle="arc3,rad=0.0"))
    ax.plot([0.86, 0.86], [0.04, 0.74], color=C_GRAY, lw=1.0, ls="--")
    ax.text(0.91, 0.39, "Training\nLoop", ha="center", va="center",
            fontsize=8, color=C_GRAY, rotation=90)

    # Training vs Evaluation label
    ax.text(0.03, 0.72, "Training\n& Eval", ha="center", va="center",
            fontsize=7.5, color=C_BLUE, rotation=90,
            bbox=dict(boxstyle="round,pad=0.2", fc=C_LBLUE, ec=C_BLUE, lw=0.8))

    save(fig, "fig_system_arch.png")


# ─────────────────────────────────────────────────────────────────────────────
# 2. TGNN ARCHITECTURE
# ─────────────────────────────────────────────────────────────────────────────
def fig_tgnn_arch():
    fig, ax = plt.subplots(figsize=(8, 9))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Figure 4.2  GRU+GAT Temporal-Spatial Encoder (TGNN)\n"
                 "TGNFeatureExtractor — models/tgnn_extractor.py",
                 fontsize=11, fontweight="bold", pad=10)

    # ── Input ──────────────────────────────────────────────────────────────
    box(ax, 0.5, 0.93, 0.82, 0.07,
        "Flat Observation Vector  (B, 5 808)",
        "B × [10-step history × 48 nodes × 12 features] + 48-dim phase mask",
        fc=C_LGRAY, ec=C_GRAY, fontsize=8.5)

    # ── Reshape ────────────────────────────────────────────────────────────
    box(ax, 0.5, 0.83, 0.70, 0.065,
        "Reshape  (T=10, B×N=48, F=12)",
        "Separate history window / node / feature dimensions",
        fc=C_LGRAY, ec=C_GRAY, fontsize=8.5)
    arrow(ax, 0.5, 0.895, 0.5, 0.863)

    # ── fc_in + ReLU ───────────────────────────────────────────────────────
    box(ax, 0.5, 0.73, 0.60, 0.065,
        "fc_in + ReLU  (F=12 → hidden=32)",
        "Linear projection per node per step → (T, B×N, 32)",
        fc=C_LPURP, ec=C_PURPLE, fontsize=8.5)
    arrow(ax, 0.5, 0.797, 0.5, 0.763)

    # ── GRU ───────────────────────────────────────────────────────────────
    box(ax, 0.5, 0.625, 0.60, 0.065,
        "GRU  (hidden_in=32 → temporal_hidden=32)",
        "Runs over T=10 steps per node · output: last hidden state (B×N, 32)",
        fc=C_LPURP, ec=C_PURPLE, fontsize=8.5)
    arrow(ax, 0.5, 0.697, 0.5, 0.658)

    # ── Temporal output label ──────────────────────────────────────────────
    ax.text(0.87, 0.625, "Temporal\nRepresentation\n(B, N=48, 32)",
            ha="center", va="center", fontsize=8, color=C_PURPLE,
            bbox=dict(boxstyle="round,pad=0.2", fc=C_LPURP, ec=C_PURPLE, lw=0.7))
    ax.plot([0.80, 0.87], [0.625, 0.625], color=C_PURPLE, lw=0.8, ls="--")

    # ── Road Graph ────────────────────────────────────────────────────────
    box(ax, 0.5, 0.51, 0.60, 0.065,
        "Static Road Graph  (edge_index: 588 edges)",
        "torch_geometric.data.Batch  —  B disconnected subgraphs",
        fc=C_LGREEN, ec=C_GREEN, fontsize=8.5)
    arrow(ax, 0.5, 0.590, 0.5, 0.543)

    # ── GATConv ───────────────────────────────────────────────────────────
    box(ax, 0.5, 0.40, 0.60, 0.065,
        "GATConv  (32 → 32, heads=2, concat=True)",
        "Spatial attention over road topology → (B×N, 64)",
        fc=C_LPURP, ec=C_PURPLE, fontsize=8.5)
    arrow(ax, 0.5, 0.475, 0.5, 0.433)

    # ── Spatial output label ───────────────────────────────────────────────
    ax.text(0.87, 0.40, "Spatial\nRepresentation\n(B, N=48, 64)",
            ha="center", va="center", fontsize=8, color=C_PURPLE,
            bbox=dict(boxstyle="round,pad=0.2", fc=C_LPURP, ec=C_PURPLE, lw=0.7))
    ax.plot([0.80, 0.87], [0.40, 0.40], color=C_PURPLE, lw=0.8, ls="--")

    # ── Per-TLS mean pool ──────────────────────────────────────────────────
    box(ax, 0.5, 0.29, 0.60, 0.065,
        "Per-TLS Mean Pooling  (12 signals × 4 nodes each)",
        "Average node embeddings per traffic signal  → (B, 12, 64)",
        fc=C_LORAN, ec=C_ORANGE, fontsize=8.5)
    arrow(ax, 0.5, 0.367, 0.5, 0.323)

    # ── Flatten ───────────────────────────────────────────────────────────
    box(ax, 0.5, 0.19, 0.60, 0.065,
        "Flatten  →  768-dim Feature Vector",
        "12 × 64 = 768  (n_tls × hidden × gat_heads)",
        fc=C_LORAN, ec=C_ORANGE, fontsize=8.5)
    arrow(ax, 0.5, 0.257, 0.5, 0.223)

    # ── PPO Policy/Value ─────────────────────────────────────────────────
    box(ax, 0.5, 0.085, 0.60, 0.065,
        "PPO Policy + Value Networks",
        "MlpPolicy — SB3 · output: MultiDiscrete([4]×12) + V(s)",
        fc=C_LRED, ec=C_RED, fontsize=8.5)
    arrow(ax, 0.5, 0.157, 0.5, 0.118)

    # ── Note ──────────────────────────────────────────────────────────────
    ax.text(0.5, 0.015,
            "Note: This is a GRU+GAT temporal-spatial encoder, not the Rossi et al. (2020)\n"
            "continuous-time TGN. Road topology is static; traffic-state features change over time.",
            ha="center", va="center", fontsize=7.5, color=C_GRAY, style="italic",
            bbox=dict(boxstyle="round,pad=0.3", fc="#FFFBEB", ec="#D97706", lw=0.8))

    save(fig, "fig_tgnn_arch.png")


# ─────────────────────────────────────────────────────────────────────────────
# 3. RL STATE-ACTION-REWARD LOOP
# ─────────────────────────────────────────────────────────────────────────────
def fig_rl_loop():
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Figure 4.3  Reinforcement Learning State-Action-Reward Loop",
                 fontsize=11, fontweight="bold", pad=8)

    # Three main blocks
    box(ax, 0.18, 0.55, 0.28, 0.22,
        "SUMO\nEnvironment",
        "KathmanduTrafficEnv\n12-signal corridor",
        fc=C_LBLUE, ec=C_BLUE, fontsize=9)

    box(ax, 0.50, 0.55, 0.28, 0.22,
        "TGNN Encoder",
        "GRU temporal +\nGAT spatial\n→ 768-dim",
        fc=C_LPURP, ec=C_PURPLE, fontsize=9)

    box(ax, 0.82, 0.55, 0.28, 0.22,
        "Centralised\nPPO Policy",
        "SB3 MlpPolicy\nMultiDiscrete([4]×12)",
        fc=C_LRED, ec=C_RED, fontsize=9)

    # State arrow: Env → TGNN
    arrow(ax, 0.32, 0.60, 0.36, 0.60, color=C_BLUE)
    ax.text(0.34, 0.63, "sₜ (5 808-dim)", ha="center", fontsize=8, color=C_BLUE)

    # Feature arrow: TGNN → PPO
    arrow(ax, 0.64, 0.60, 0.68, 0.60, color=C_PURPLE)
    ax.text(0.66, 0.63, "φ(sₜ) (768-dim)", ha="center", fontsize=8, color=C_PURPLE)

    # Action arrow: PPO → Env (bottom arc)
    ax.annotate("", xy=(0.18, 0.44), xytext=(0.82, 0.44),
                arrowprops=dict(arrowstyle="-|>", color=C_RED, lw=1.5,
                                mutation_scale=12, connectionstyle="arc3,rad=-0.3"))
    ax.text(0.50, 0.27, "aₜ  =  MultiDiscrete([4]×12)\n(phase index for each of 12 signals)",
            ha="center", va="center", fontsize=8.5, color=C_RED,
            bbox=dict(boxstyle="round,pad=0.25", fc=C_LRED, ec=C_RED, lw=0.8))

    # Reward text
    box(ax, 0.50, 0.10, 0.75, 0.10,
        "Reward:  Rₜ = −Σwait/1000 − Σqueue/100 + arrived×0.5 + speed_frac×0.2",
        fc="#FFFBEB", ec="#D97706", fontsize=8.5)
    arrow(ax, 0.18, 0.44, 0.18, 0.155, color=C_ORANGE)
    ax.text(0.10, 0.30, "Rₜ", ha="center", fontsize=10, color=C_ORANGE, fontweight="bold")

    # Step annotation
    ax.text(0.50, 0.92,
            "Each step: Δt = 5 s simulated  ·  MIN_GREEN = 10 s  ·  MAX_STEPS = 600",
            ha="center", fontsize=8.5, color=C_GRAY,
            bbox=dict(boxstyle="round,pad=0.2", fc=C_LGRAY, ec=C_GRAY, lw=0.7))

    save(fig, "fig_rl_loop.png")


# ─────────────────────────────────────────────────────────────────────────────
# 4. TRAINING PIPELINE
# ─────────────────────────────────────────────────────────────────────────────
def fig_training_pipeline():
    fig, ax = plt.subplots(figsize=(9, 6))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Figure 4.4  Training Pipeline",
                 fontsize=11, fontweight="bold", pad=8)

    steps = [
        (0.08, "Load SUMO Network\n& Route File",         C_LTEAL,  C_TEAL),
        (0.21, "Instantiate 12 Parallel\nKathmanduTrafficEnv",  C_LBLUE, C_BLUE),
        (0.34, "SubprocVecEnv\n(12 workers)",              C_LBLUE,  C_BLUE),
        (0.47, "Build PPO Model\n(TGNN feature extractor)", C_LPURP, C_PURPLE),
        (0.60, "PPO Training Loop\n(500 000 timesteps)",   C_LRED,   C_RED),
        (0.73, "Checkpoint Save\nevery 10 000 steps",      C_LGREEN, C_GREEN),
        (0.86, "Final Model\nppo_kathmandu_parallel_final.zip", C_LORAN, C_ORANGE),
    ]

    for x, lbl, fc, ec in steps:
        box(ax, x, 0.75, 0.11, 0.14, lbl, fc=fc, ec=ec, fontsize=8)
    for i in range(len(steps) - 1):
        arrow(ax, steps[i][0] + 0.055, 0.75, steps[i+1][0] - 0.055, 0.75)

    # PPO hyperparameters table
    params = [
        ("n_steps", "2 048"), ("batch_size", "64"), ("n_epochs", "10"),
        ("learning_rate", "3×10⁻⁴"), ("gamma", "0.99"), ("gae_lambda", "0.95"),
        ("clip_range", "0.2"), ("ent_coef", "0.01"), ("n_workers", "12"),
        ("total_timesteps", "500 000"), ("device", "CPU (Colab)"), ("feature_extractor", "TGNN"),
    ]
    ax.text(0.50, 0.53, "PPO Hyperparameters (verified from scripts/train_parallel.py)",
            ha="center", fontsize=9, fontweight="bold", color=C_BLACK)

    cols = 4
    for idx, (k, v) in enumerate(params):
        row = idx // cols
        col = idx % cols
        bx = 0.10 + col * 0.23
        by = 0.43 - row * 0.08
        ax.text(bx, by, f"{k}:", ha="right", va="center",
                fontsize=8.5, color=C_GRAY, fontweight="bold")
        ax.text(bx + 0.02, by, v, ha="left", va="center",
                fontsize=8.5, color=C_BLACK)

    ax.text(0.50, 0.05,
            "Google Colab CPU  ·  Training is CPU-bound (SUMO simulation overhead)  ·  "
            "12 independent SUMO processes via SubprocVecEnv",
            ha="center", fontsize=8, color=C_GRAY, style="italic")

    save(fig, "fig_training_pipeline.png")


# ─────────────────────────────────────────────────────────────────────────────
# 5. EVALUATION PIPELINE
# ─────────────────────────────────────────────────────────────────────────────
def fig_eval_pipeline():
    fig, ax = plt.subplots(figsize=(9, 5.5))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Figure 4.5  Evaluation Pipeline",
                 fontsize=11, fontweight="bold", pad=8)

    # Top row: 5 policies
    policies = ["fixed_time", "random", "max_pressure", "rl_det", "rl_stoch"]
    colors   = [C_TEAL, C_GRAY, C_ORANGE, C_PURPLE, C_RED]
    lcolors  = [C_LTEAL, C_LGRAY, C_LORAN, C_LPURP, C_LRED]

    for i, (pol, fc, ec) in enumerate(zip(policies, lcolors, colors)):
        bx = 0.08 + i * 0.21
        box(ax, bx, 0.85, 0.18, 0.09, pol, fc=fc, ec=ec, fontsize=8)
        arrow(ax, bx, 0.805, bx, 0.74)

    # SUMO eval environment
    box(ax, 0.50, 0.67, 0.90, 0.09,
        "SUMO Evaluation Environment  ·  5 seeds × 600 steps  ·  same route file for all policies",
        fc=C_LBLUE, ec=C_BLUE, fontsize=9)
    arrow(ax, 0.50, 0.625, 0.50, 0.56)

    # Metrics collection
    box(ax, 0.50, 0.49, 0.90, 0.09,
        "Metric Collection:  avg_wait_time_s  ·  avg_queue_length  ·  total_throughput  ·  total_reward  ·  avg_speed_mps",
        fc=C_LGRAY, ec=C_GRAY, fontsize=8.5)
    arrow(ax, 0.50, 0.445, 0.50, 0.38)

    # Stats test
    box(ax, 0.50, 0.31, 0.90, 0.09,
        "Statistical Analysis:  Exact Paired Sign-Flip Permutation Test  (rl_stoch vs fixed_time, n=5)",
        fc=C_LGREEN, ec=C_GREEN, fontsize=9)
    arrow(ax, 0.50, 0.265, 0.50, 0.20)

    # Results
    box(ax, 0.50, 0.13, 0.90, 0.09,
        "Results:  evaluation.json  ·  evaluation_series.json  ·  evaluation_plots/*.png  ·  evaluation_report.md",
        fc=C_LORAN, ec=C_ORANGE, fontsize=9)

    # Note about rl_det
    ax.text(0.50, 0.035,
            "Note: rl_det (deterministic/greedy rollout) collapses due to missing phase-index memory — "
            "documented failure mode; confirmed via diag_rl_det.py.",
            ha="center", fontsize=7.5, color=C_GRAY, style="italic")

    save(fig, "fig_eval_pipeline.png")


# ─────────────────────────────────────────────────────────────────────────────
# 6. DFD LEVEL 0
# ─────────────────────────────────────────────────────────────────────────────
def fig_dfd0():
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Figure 4.6  Data Flow Diagram — Level 0 (Context Diagram)",
                 fontsize=11, fontweight="bold", pad=8)

    # Central process
    circ = plt.Circle((0.50, 0.50), 0.18, fc=C_LBLUE, ec=C_BLUE, lw=2)
    ax.add_patch(circ)
    ax.text(0.50, 0.52, "Smart Traffic", ha="center", va="center",
            fontsize=9, fontweight="bold", color=C_BLACK)
    ax.text(0.50, 0.46, "Signal Control\nSystem", ha="center", va="center",
            fontsize=9, fontweight="bold", color=C_BLACK)

    # External entities
    entities = [
        (0.08, 0.85, "Road Network\n(OSM/SUMO)"),
        (0.92, 0.85, "Traffic\nOperator"),
        (0.08, 0.15, "SUMO\nSimulator"),
        (0.92, 0.15, "Dashboard /\nMonitor"),
    ]
    for ex, ey, lbl in entities:
        rect = FancyBboxPatch((ex - 0.10, ey - 0.07), 0.20, 0.14,
                              boxstyle="square,pad=0.01",
                              fc=C_LGRAY, ec=C_GRAY, lw=1.5)
        ax.add_patch(rect)
        ax.text(ex, ey, lbl, ha="center", va="center", fontsize=8.5,
                fontweight="bold", color=C_BLACK, multialignment="center")

    # Arrows with labels
    flows = [
        (0.08, 0.78, 0.35, 0.62, "Network topology\n(net.xml)"),
        (0.92, 0.78, 0.65, 0.62, "Config / policy\nparameters"),
        (0.08, 0.22, 0.35, 0.38, "Vehicle states\n(TraCI)"),
        (0.65, 0.38, 0.92, 0.22, "Signal phases\n(actions)"),
        (0.65, 0.62, 0.92, 0.78, "Performance\nmetrics"),
        (0.35, 0.62, 0.08, 0.78, "Training\nfeedback (reward)"),
    ]
    for x0, y0, x1, y1, lbl in flows:
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle="<->", color=C_GRAY, lw=1.3, mutation_scale=10))
        ax.text((x0+x1)/2, (y0+y1)/2, lbl, ha="center", va="center",
                fontsize=7.5, color=C_GRAY,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none"))

    save(fig, "fig_dfd0.png")


# ─────────────────────────────────────────────────────────────────────────────
# 7. DFD LEVEL 1
# ─────────────────────────────────────────────────────────────────────────────
def fig_dfd1():
    fig, ax = plt.subplots(figsize=(10, 7))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Figure 4.7  Data Flow Diagram — Level 1",
                 fontsize=11, fontweight="bold", pad=8)

    # Processes
    procs = [
        (0.15, 0.80, "P1\nLoad Network\n& Graph",     C_LTEAL, C_TEAL),
        (0.50, 0.80, "P2\nGenerate\nRoutes",           C_LGRAY, C_GRAY),
        (0.85, 0.80, "P3\nSUMO\nSimulation",           C_LBLUE, C_BLUE),
        (0.15, 0.45, "P4\nObservation\nExtraction",    C_LBLUE, C_BLUE),
        (0.50, 0.45, "P5\nTGNN Feature\nExtraction",   C_LPURP, C_PURPLE),
        (0.85, 0.45, "P6\nPPO Policy\nDecision",       C_LRED,  C_RED),
        (0.15, 0.12, "P7\nReward\nComputation",        C_LORAN, C_ORANGE),
        (0.50, 0.12, "P8\nCheckpoint /\nEvaluation",   C_LGREEN,C_GREEN),
        (0.85, 0.12, "P9\nDashboard\nMonitoring",      C_LTEAL, C_TEAL),
    ]
    for px, py, lbl, fc, ec in procs:
        circ = plt.Circle((px, py), 0.09, fc=fc, ec=ec, lw=1.5)
        ax.add_patch(circ)
        ax.text(px, py, lbl, ha="center", va="center",
                fontsize=7.5, fontweight="bold", color=C_BLACK, multialignment="center")

    # Data stores
    stores = [
        (0.50, 0.63, "DS1: road_graph.json\n(48 nodes, 588 edges)"),
        (0.50, 0.29, "DS2: evaluation.json / monitor.csv"),
    ]
    for sx, sy, lbl in stores:
        ax.plot([sx-0.17, sx+0.17], [sy+0.025, sy+0.025], color=C_GRAY, lw=1.5)
        ax.plot([sx-0.17, sx+0.17], [sy-0.025, sy-0.025], color=C_GRAY, lw=1.5)
        ax.text(sx, sy, lbl, ha="center", va="center", fontsize=7.5, color=C_BLACK)

    # Arrows (simplified key flows)
    flow_arrows = [
        (0.15, 0.71, 0.15, 0.54),   # P1→P4
        (0.24, 0.80, 0.41, 0.80),   # P1→P2
        (0.59, 0.80, 0.76, 0.80),   # P2→P3
        (0.85, 0.71, 0.85, 0.54),   # P3→P6
        (0.76, 0.45, 0.59, 0.45),   # P6→P5
        (0.41, 0.45, 0.24, 0.45),   # P5→P4
        (0.15, 0.36, 0.15, 0.21),   # P4→P7
        (0.24, 0.12, 0.41, 0.12),   # P7→P8
        (0.59, 0.12, 0.76, 0.12),   # P8→P9
        (0.50, 0.36, 0.50, 0.315),  # P5→DS2
        (0.50, 0.655, 0.50, 0.54),  # DS1→P5
    ]
    for x0, y0, x1, y1 in flow_arrows:
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle="-|>", color=C_GRAY, lw=1.1,
                                    mutation_scale=9))

    save(fig, "fig_dfd1.png")


# ─────────────────────────────────────────────────────────────────────────────
# 8. USE-CASE DIAGRAM
# ─────────────────────────────────────────────────────────────────────────────
def fig_usecase():
    fig, ax = plt.subplots(figsize=(10, 7))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Figure 4.8  Use-Case Diagram",
                 fontsize=11, fontweight="bold", pad=8)

    # System boundary
    rect = FancyBboxPatch((0.18, 0.05), 0.64, 0.88,
                          boxstyle="round,pad=0.01",
                          fc="#F8FAFC", ec=C_BLUE, lw=2, ls="--")
    ax.add_patch(rect)
    ax.text(0.50, 0.97, "Smart Traffic Signal Control System",
            ha="center", va="center", fontsize=10, fontweight="bold", color=C_BLUE)

    # Use cases (ellipses)
    uc_data = [
        (0.50, 0.83, "UC-01\nRun Simulation Episode"),
        (0.50, 0.70, "UC-02\nObserve Traffic State"),
        (0.50, 0.57, "UC-03\nSelect Signal Phase"),
        (0.50, 0.44, "UC-04\nCompute Reward"),
        (0.50, 0.31, "UC-05\nEvaluate Policy Performance"),
        (0.50, 0.18, "UC-06\nMonitor Dashboard / Detect Stalls"),
    ]
    for ux, uy, lbl in uc_data:
        ell = mpatches.Ellipse((ux, uy), 0.40, 0.085,
                               fc=C_LBLUE, ec=C_BLUE, lw=1.3)
        ax.add_patch(ell)
        ax.text(ux, uy, lbl, ha="center", va="center",
                fontsize=8, fontweight="bold", color=C_BLACK, multialignment="center")

    # Actors (stick figures via text symbols)
    actors = [
        (0.06, 0.55, "System\nResearcher\n/ Developer"),
        (0.94, 0.55, "Traffic\nOperator\n/ User"),
    ]
    for ax_x, ax_y, lbl in actors:
        # head
        circ = plt.Circle((ax_x, ax_y + 0.10), 0.025, fc="white", ec=C_GRAY, lw=1.5)
        ax.add_patch(circ)
        # body
        ax.plot([ax_x, ax_x],       [ax_y + 0.075, ax_y - 0.02], color=C_GRAY, lw=1.5)
        ax.plot([ax_x - 0.04, ax_x + 0.04], [ax_y + 0.04, ax_y + 0.04], color=C_GRAY, lw=1.5)
        ax.plot([ax_x, ax_x - 0.03], [ax_y - 0.02, ax_y - 0.09], color=C_GRAY, lw=1.5)
        ax.plot([ax_x, ax_x + 0.03], [ax_y - 0.02, ax_y - 0.09], color=C_GRAY, lw=1.5)
        ax.text(ax_x, ax_y - 0.12, lbl, ha="center", va="top",
                fontsize=8, color=C_GRAY, fontweight="bold", multialignment="center")

    # Lines from actors to use cases
    researcher_ucs = [0.83, 0.70, 0.57, 0.44, 0.31]
    operator_ucs   = [0.83, 0.70, 0.31, 0.18]

    for uy in researcher_ucs:
        ax.plot([0.085, 0.30], [0.55, uy], color=C_GRAY, lw=0.8, ls="-")
    for uy in operator_ucs:
        ax.plot([0.915, 0.70], [0.55, uy], color=C_GRAY, lw=0.8, ls="-")

    save(fig, "fig_usecase.png")


# ─────────────────────────────────────────────────────────────────────────────
# 9. ACTIVITY DIAGRAM
# ─────────────────────────────────────────────────────────────────────────────
def fig_activity():
    fig, ax = plt.subplots(figsize=(5, 12))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Figure 4.9  Activity Diagram — Training Episode",
                 fontsize=11, fontweight="bold", pad=8)

    cx = 0.50
    items = [
        # (y,    kind,  label,                          fc,      ec)
        (0.955, "start", "", C_BLACK, C_BLACK),
        (0.88, "act",   "Initialise SUMO Simulation\n(load net + route file)", C_LBLUE, C_BLUE),
        (0.77, "act",   "Reset Environment\n(clear queues, zero history)", C_LGRAY, C_GRAY),
        (0.66, "act",   "Observe Traffic State\n(48-node × 12-feat snapshot)", C_LBLUE, C_BLUE),
        (0.55, "act",   "TGNN Forward Pass\n(GRU → GAT → 768-dim)", C_LPURP, C_PURPLE),
        (0.44, "act",   "PPO Sample Action\nMultiDiscrete([4]×12)", C_LRED, C_RED),
        (0.33, "dec",   "MIN_GREEN\nElapsed?", C_LGRAY, C_GRAY),
        (0.23, "act",   "Apply Phase via TraCI\n(advance SUMO Δt=5 s)", C_LBLUE, C_BLUE),
        (0.13, "act",   "Compute Reward\n−wait/1000 − queue/100 + …", C_LORAN, C_ORANGE),
        (0.04, "end",   "", C_BLACK, C_BLACK),
    ]

    for (y, kind, lbl, fc, ec) in items:
        if kind == "start":
            circ = plt.Circle((cx, y), 0.025, fc=C_BLACK, ec=C_BLACK)
            ax.add_patch(circ)
        elif kind == "end":
            circ = plt.Circle((cx, y), 0.025, fc=C_BLACK, ec=C_BLACK)
            ax.add_patch(circ)
            circ2 = plt.Circle((cx, y), 0.038, fc="none", ec=C_BLACK, lw=2)
            ax.add_patch(circ2)
        elif kind == "dec":
            diamond = plt.Polygon(
                [[cx, y+0.05], [cx+0.15, y], [cx, y-0.05], [cx-0.15, y]],
                fc=fc, ec=ec, lw=1.3
            )
            ax.add_patch(diamond)
            ax.text(cx, y, lbl, ha="center", va="center",
                    fontsize=8, fontweight="bold", color=C_BLACK, multialignment="center")
        else:
            box(ax, cx, y, 0.60, 0.075, lbl, fc=fc, ec=ec, fontsize=8.5)

    # Straight arrows
    y_pairs = [(0.93, 0.918), (0.918, 0.802), (0.802, 0.697),
               (0.697, 0.587), (0.587, 0.477), (0.477, 0.38),
               (0.28, 0.267), (0.267, 0.167), (0.167, 0.065)]
    for ya, yb in y_pairs:
        arrow(ax, cx, ya, cx, yb)

    # Decision: YES → apply; NO → loop back
    arrow(ax, cx - 0.15, 0.33, cx - 0.29, 0.33, color=C_GRAY)
    ax.plot([cx - 0.29, cx - 0.29], [0.33, 0.66], color=C_GRAY, lw=1.2)
    arrow(ax, cx - 0.29, 0.66, cx - 0.30, 0.66, color=C_GRAY)
    ax.text(cx - 0.215, 0.345, "No\n(hold phase)", ha="center", fontsize=7.5, color=C_GRAY)
    arrow(ax, cx + 0.15, 0.33, cx + 0.30, 0.33, color=C_GRAY)
    ax.plot([cx + 0.30, cx + 0.30], [0.33, 0.26], color=C_GRAY, lw=1.2)
    arrow(ax, cx + 0.30, 0.26, cx + 0.305, 0.26, color=C_GRAY)
    ax.text(cx + 0.215, 0.345, "Yes\n(change phase)", ha="center", fontsize=7.5, color=C_GRAY)

    # Loop: step_count < MAX_STEPS → back to Observe
    ax.plot([cx+0.38, 0.93], [0.13, 0.13], color=C_GREEN, lw=1.0, ls="--")
    ax.plot([0.93, 0.93], [0.13, 0.66], color=C_GREEN, lw=1.0, ls="--")
    ax.annotate("", xy=(cx+0.30, 0.66), xytext=(0.93, 0.66),
                arrowprops=dict(arrowstyle="-|>", color=C_GREEN, lw=1.0, mutation_scale=9))
    ax.text(0.95, 0.40, "step < MAX_STEPS", ha="left", va="center",
            fontsize=7.5, color=C_GREEN, rotation=90)

    save(fig, "fig_activity.png")


# ─────────────────────────────────────────────────────────────────────────────
# 10. SEQUENCE DIAGRAM
# ─────────────────────────────────────────────────────────────────────────────
def fig_sequence():
    fig, ax = plt.subplots(figsize=(11, 7))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Figure 4.10  Sequence Diagram — Single Training Step",
                 fontsize=11, fontweight="bold", pad=8)

    lifelines = [
        (0.10, "train_parallel\n.py", C_LGRAY, C_GRAY),
        (0.28, "SubprocVecEnv\n(12 workers)", C_LBLUE, C_BLUE),
        (0.46, "KathmanduTrafficEnv\n(env/sumo_env.py)", C_LBLUE, C_BLUE),
        (0.64, "SUMO / TraCI", C_LTEAL, C_TEAL),
        (0.82, "TGNFeatureExtractor\n(PPO forward pass)", C_LPURP, C_PURPLE),
    ]

    # Draw lifeline headers
    for lx, lbl, fc, ec in lifelines:
        box(ax, lx, 0.93, 0.15, 0.09, lbl, fc=fc, ec=ec, fontsize=8)
        ax.plot([lx, lx], [0.885, 0.05], color=ec, lw=1, ls="--")

    # Messages
    messages = [
        # (from_x, to_x, y, label, is_return)
        (0.10, 0.28, 0.82, "collect_rollout()", False),
        (0.28, 0.46, 0.75, "step(actions)", False),
        (0.46, 0.64, 0.68, "traci.simulationStep()\n× DELTA_TIME", False),
        (0.64, 0.46, 0.61, "lane states (queues, waits,\ncounts, speed)", True),
        (0.46, 0.28, 0.54, "obs (5808-dim),\nreward, done", True),
        (0.28, 0.82, 0.47, "forward(obs_batch)", False),
        (0.82, 0.64, 0.40, "GRU → GAT →\n768-dim features", False),
        (0.64, 0.82, 0.33, "feature vector", True),
        (0.82, 0.28, 0.26, "actions (MultiDiscrete)", True),
        (0.28, 0.10, 0.19, "rollout buffer\n(n_steps=2048)", True),
        (0.10, 0.82, 0.12, "ppo.learn() gradient step", False),
    ]

    for fx, tx, my, lbl, is_ret in messages:
        ls = "--" if is_ret else "-"
        color = C_GRAY if not is_ret else C_ORANGE
        ax.annotate("", xy=(tx, my), xytext=(fx, my),
                    arrowprops=dict(arrowstyle="-|>", color=color, lw=1.3,
                                    mutation_scale=10, linestyle=ls))
        mx = (fx + tx) / 2
        ax.text(mx, my + 0.025, lbl, ha="center", va="bottom",
                fontsize=7.5, color=color, multialignment="center")

    # Activation boxes
    for lx, _, fc, ec in lifelines:
        for ystart, yend in [(0.82, 0.12)]:
            rect = FancyBboxPatch((lx - 0.01, yend), 0.02, ystart - yend,
                                  boxstyle="square,pad=0",
                                  fc=fc, ec=ec, lw=0.8, alpha=0.4)
            ax.add_patch(rect)

    save(fig, "fig_sequence.png")


# ─────────────────────────────────────────────────────────────────────────────
# 11. CLASS DIAGRAM
# ─────────────────────────────────────────────────────────────────────────────
def fig_class():
    fig, ax = plt.subplots(figsize=(11, 8))
    ax.set_xlim(0, 1); ax.set_ylim(0, 1)
    ax.axis("off")
    ax.set_title("Figure 4.11  Class Diagram (Key System Components)",
                 fontsize=11, fontweight="bold", pad=8)

    def class_box(ax, x, y, name, stereotype, attributes, methods, fc, ec, w=0.22, row_h=0.038):
        rows = 2 + len(attributes) + 1 + len(methods)
        total_h = rows * row_h
        rx = x - w/2; ry = y - total_h/2

        # Outer border
        rect = FancyBboxPatch((rx, ry), w, total_h,
                              boxstyle="square,pad=0.005",
                              fc="white", ec=ec, lw=1.5)
        ax.add_patch(rect)

        # Stereotype row
        ax.fill_between([rx, rx+w], [ry+total_h-row_h, ry+total_h-row_h],
                        [ry+total_h, ry+total_h], color=fc, alpha=0.9)
        ax.text(x, ry+total_h - row_h/2, f"«{stereotype}»",
                ha="center", va="center", fontsize=7, color=ec, style="italic")

        # Name row
        ax.fill_between([rx, rx+w], [ry+total_h-2*row_h, ry+total_h-2*row_h],
                        [ry+total_h-row_h, ry+total_h-row_h], color=fc, alpha=0.6)
        ax.text(x, ry+total_h - 1.5*row_h, name,
                ha="center", va="center", fontsize=8.5, fontweight="bold", color=C_BLACK)
        ax.plot([rx, rx+w], [ry+total_h-2*row_h, ry+total_h-2*row_h], color=ec, lw=0.8)

        # Attributes
        for i, attr in enumerate(attributes):
            ay = ry + total_h - (2 + i + 0.5) * row_h
            ax.text(rx + 0.008, ay, f"  {attr}", ha="left", va="center",
                    fontsize=7, color=C_BLACK, family="monospace")

        # Divider
        div_y = ry + total_h - (2 + len(attributes)) * row_h
        ax.plot([rx, rx+w], [div_y, div_y], color=ec, lw=0.8)

        # Methods
        for i, meth in enumerate(methods):
            my = div_y - (i + 0.5) * row_h
            ax.text(rx + 0.008, my, f"  {meth}", ha="left", va="center",
                    fontsize=7, color=C_BLACK, family="monospace")

        return x, y

    # Classes
    class_box(ax, 0.15, 0.72, "KathmanduTrafficEnv", "class",
              ["tls_ids: List[str]", "n_tls: int = 12", "n_nodes: int = 48",
               "observation_space: Box", "action_space: MultiDiscrete"],
              ["reset() → obs", "step(action) → tuple",
               "_observe() → np.ndarray", "_get_reward() → float",
               "action_masks() → np.ndarray"],
              C_LBLUE, C_BLUE, w=0.25)

    class_box(ax, 0.50, 0.72, "TGNFeatureExtractor", "class",
              ["n_tls: int = 12", "n_nodes: int = 48", "history_steps: int = 10",
               "n_feats: int = 12", "edge_index: Tensor"],
              ["forward(obs) → Tensor",
               "fc_in: Linear(12→32)",
               "temporal: GRU(32→32)",
               "gat: GATConv(32→32, h=2)"],
              C_LPURP, C_PURPLE, w=0.25)

    class_box(ax, 0.83, 0.72, "PPO", "class",
              ["policy: MlpPolicy", "n_steps: int = 2048",
               "batch_size: int = 64", "learning_rate: float = 3e-4"],
              ["learn(total_timesteps)", "predict(obs) → action",
               "save(path)", "load(path, env)"],
              C_LRED, C_RED, w=0.25)

    class_box(ax, 0.15, 0.32, "RoadGraph", "dataclass",
              ["tls_ids: List[str]", "node_lanes: List[Tuple]",
               "edge_index: List[Tuple]", "edge_attr: List[List]",
               "lanes_per_tls: int = 4"],
              ["n_nodes → int",
               "to_dict() → Dict", "from_dict(d) → RoadGraph"],
              C_LGREEN, C_GREEN, w=0.25)

    class_box(ax, 0.50, 0.32, "SubprocVecEnv", "class",
              ["n_envs: int = 12", "observation_space: Box",
               "action_space: MultiDiscrete"],
              ["reset() → obs", "step(actions) → tuple",
               "close()"],
              C_LGRAY, C_GRAY, w=0.25)

    class_box(ax, 0.83, 0.32, "DemoWebServer", "class",
              ["host: str", "port: int = 8888",
               "stall_state: Dict"],
              ["run()", "_stall_monitor()",
               "_phase_history()", "generate_report()"],
              C_LTEAL, C_TEAL, w=0.25)

    # Relationships
    rels = [
        (0.15, 0.60, 0.15, 0.44, "uses", C_GREEN),          # Env uses RoadGraph
        (0.37, 0.72, 0.37, 0.72, "", C_GRAY),
        (0.50, 0.60, 0.50, 0.44, "uses", C_GREEN),           # TGN uses SubprocVecEnv
        (0.38, 0.72, 0.62, 0.72, "1..*", C_PURPLE),          # Env ←uses→ TGN
        (0.63, 0.72, 0.71, 0.72, "1..1", C_RED),             # TGN → PPO
        (0.15, 0.60, 0.38, 0.44, "1..*", C_GRAY),
        (0.50, 0.44, 0.73, 0.44, "monitors", C_TEAL),
    ]
    for x0, y0, x1, y1, lbl, col in rels:
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle="-|>", color=col, lw=1.0, mutation_scale=8))
        if lbl:
            ax.text((x0+x1)/2, (y0+y1)/2 + 0.015, lbl, ha="center",
                    fontsize=7, color=col)

    save(fig, "fig_class.png")


# ─────────────────────────────────────────────────────────────────────────────
# 12. LEARNING CURVE
# ─────────────────────────────────────────────────────────────────────────────
def fig_learning_curve():
    lc_path = os.path.join(ROOT, "results", "learning_curve.json")
    with open(lc_path) as fh:
        lc = json.load(fh)

    labels, rewards, stds, served = [], [], [], []
    for entry in lc:
        ts = entry.get("timesteps")
        labels.append(f"{ts//1000}K" if ts else "Final")
        rewards.append(entry["mean_reward"])
        stds.append(entry["std_reward"])
        served.append(entry["mean_served"])

    x = np.arange(len(labels))
    rw = np.array(rewards)
    st = np.array(stds)
    sv = np.array(served)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11, 4.5))
    fig.suptitle("Figure 5.3  Learning Curve — Mean Episode Reward & Vehicles Served\n"
                 "(3 seeds × 200 evaluation steps per checkpoint)",
                 fontsize=11, fontweight="bold")

    # Left: reward
    ax1.plot(x, rw, marker="o", color=C_BLUE, linewidth=2, label="Mean reward")
    ax1.fill_between(x, rw - st, rw + st, alpha=0.20, color=C_BLUE, label="±1 SD")
    ax1.set_xticks(x); ax1.set_xticklabels(labels)
    ax1.set_xlabel("Training Checkpoint", fontsize=10)
    ax1.set_ylabel("Mean Episode Reward", fontsize=10)
    ax1.set_title("Episode Reward vs Checkpoint", fontsize=10)
    ax1.legend(fontsize=9); ax1.grid(True, alpha=0.3)

    # Right: vehicles served
    ax2.bar(x, sv, color=C_GREEN, alpha=0.75, label="Mean vehicles served")
    ax2.set_xticks(x); ax2.set_xticklabels(labels)
    ax2.set_xlabel("Training Checkpoint", fontsize=10)
    ax2.set_ylabel("Mean Vehicles Served", fontsize=10)
    ax2.set_title("Vehicles Served vs Checkpoint", fontsize=10)
    ax2.set_ylim(0, 480)
    ax2.legend(fontsize=9); ax2.grid(True, alpha=0.3, axis="y")

    plt.tight_layout()
    save(fig, "fig_learning_curve.png")


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    print("Generating diagrams →", OUTDIR)
    fig_system_arch()
    fig_tgnn_arch()
    fig_rl_loop()
    fig_training_pipeline()
    fig_eval_pipeline()
    fig_dfd0()
    fig_dfd1()
    fig_usecase()
    fig_activity()
    fig_sequence()
    fig_class()
    fig_learning_curve()
    print("\nAll diagrams generated.")
