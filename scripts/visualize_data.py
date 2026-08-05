"""
Visualize Kathmandu traffic simulation input data from kathmandu.rou.xml.
Produces charts saved to results/data_viz/ and displays them.
"""

import os
import xml.etree.ElementTree as ET
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.gridspec as gridspec
from collections import Counter

DATA_FILE = os.path.join(os.path.dirname(__file__), "../data/kathmandu.rou.xml")
OUT_DIR   = os.path.join(os.path.dirname(__file__), "../results/data_viz")
os.makedirs(OUT_DIR, exist_ok=True)

# ── Parse XML ────────────────────────────────────────────────────────────────
tree = ET.parse(DATA_FILE)
root = tree.getroot()

vtypes = {}
for vt in root.findall("vType"):
    vtypes[vt.get("id")] = {
        "length_m":   float(vt.get("length")),
        "max_speed":  float(vt.get("maxSpeed")),
        "accel":      float(vt.get("accel")),
        "decel":      float(vt.get("decel")),
    }

trips = []
for t in root.findall("trip"):
    trips.append({
        "id":       t.get("id"),
        "type":     t.get("type"),
        "depart":   float(t.get("depart")),
    })

df = pd.DataFrame(trips)
df["depart_min"] = df["depart"] / 60.0   # seconds → minutes
df["depart_bin"] = (df["depart_min"] // 5) * 5   # 5-min bins

print(f"Total vehicles : {len(df)}")
print(f"Simulation span: {df['depart'].min():.0f}s – {df['depart'].max():.0f}s "
      f"({df['depart'].max()/3600:.2f} h)")
print("Vehicle counts :", dict(Counter(df["type"])))

# ── Colour map ────────────────────────────────────────────────────────────────
COLORS = {
    "motorcycle": "#f4a261",
    "car":        "#2196f3",
    "microbus":   "#4caf50",
    "bus":        "#e53935",
    "tempo":      "#9c27b0",
}

# ════════════════════════════════════════════════════════════════════════════
# Figure 1 – Overview dashboard
# ════════════════════════════════════════════════════════════════════════════
fig = plt.figure(figsize=(16, 12))
fig.patch.set_facecolor("#0e1117")
gs = gridspec.GridSpec(2, 3, figure=fig, hspace=0.42, wspace=0.38)

# ── 1a  Pie: vehicle mix ──────────────────────────────────────────────────
ax1 = fig.add_subplot(gs[0, 0])
counts = df["type"].value_counts()
wedge_colors = [COLORS.get(t, "#888") for t in counts.index]
wedges, texts, autotexts = ax1.pie(
    counts.values,
    labels=counts.index,
    colors=wedge_colors,
    autopct="%1.1f%%",
    startangle=90,
    wedgeprops=dict(width=0.6, edgecolor="#0e1117", linewidth=2),
    textprops=dict(color="white", fontsize=9),
)
for at in autotexts:
    at.set_fontsize(8)
ax1.set_facecolor("#0e1117")
ax1.set_title("Vehicle Mix", color="white", fontsize=12, pad=10)

# ── 1b  Bar: vehicle counts ───────────────────────────────────────────────
ax2 = fig.add_subplot(gs[0, 1])
ax2.set_facecolor("#1a1f2e")
bars = ax2.bar(counts.index, counts.values,
               color=[COLORS.get(t, "#888") for t in counts.index],
               edgecolor="#0e1117", linewidth=1.2)
for bar, val in zip(bars, counts.values):
    ax2.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 1,
             str(val), ha="center", va="bottom", color="white", fontsize=9)
ax2.set_xlabel("Vehicle Type", color="#aaa", fontsize=10)
ax2.set_ylabel("Count", color="#aaa", fontsize=10)
ax2.set_title("Fleet Count by Type", color="white", fontsize=12)
ax2.tick_params(colors="white")
ax2.spines[:].set_color("#2a2f3e")

# ── 1c  Vehicle type properties ───────────────────────────────────────────
ax3 = fig.add_subplot(gs[0, 2])
ax3.set_facecolor("#1a1f2e")
types   = list(vtypes.keys())
speeds  = [v["max_speed"] * 3.6 for v in vtypes.values()]   # m/s → km/h
lengths = [v["length_m"] for v in vtypes.values()]
x = np.arange(len(types))
w = 0.35
b1 = ax3.bar(x - w/2, speeds,  w, label="Max Speed (km/h)", color="#00aaff", alpha=0.85)
b2 = ax3.bar(x + w/2, lengths, w, label="Length (m)",        color="#ff6b6b", alpha=0.85)
ax3.set_xticks(x)
ax3.set_xticklabels(types, rotation=15, ha="right", color="white", fontsize=8)
ax3.set_title("Speed & Length by Type", color="white", fontsize=12)
ax3.tick_params(colors="white")
ax3.spines[:].set_color("#2a2f3e")
ax3.legend(fontsize=8, facecolor="#1a1f2e", labelcolor="white", edgecolor="#2a2f3e")

# ── 1d  Histogram: departure time distribution ────────────────────────────
ax4 = fig.add_subplot(gs[1, :2])
ax4.set_facecolor("#1a1f2e")
for vtype, grp in df.groupby("type"):
    ax4.hist(grp["depart_min"], bins=30, alpha=0.75,
             label=vtype, color=COLORS.get(vtype, "#888"),
             edgecolor="none")
ax4.set_xlabel("Simulation Time (minutes)", color="#aaa", fontsize=10)
ax4.set_ylabel("Vehicles Departing", color="#aaa", fontsize=10)
ax4.set_title("Vehicle Departure Time Distribution", color="white", fontsize=12)
ax4.tick_params(colors="white")
ax4.spines[:].set_color("#2a2f3e")
ax4.legend(fontsize=9, facecolor="#1a1f2e", labelcolor="white", edgecolor="#2a2f3e")

# ── 1e  Cumulative departures ─────────────────────────────────────────────
ax5 = fig.add_subplot(gs[1, 2])
ax5.set_facecolor("#1a1f2e")
df_sorted = df.sort_values("depart_min")
ax5.plot(df_sorted["depart_min"],
         np.arange(1, len(df_sorted) + 1),
         color="#00aaff", linewidth=2)
ax5.fill_between(df_sorted["depart_min"],
                 np.arange(1, len(df_sorted) + 1),
                 alpha=0.15, color="#00aaff")
ax5.set_xlabel("Simulation Time (minutes)", color="#aaa", fontsize=10)
ax5.set_ylabel("Cumulative Vehicles", color="#aaa", fontsize=10)
ax5.set_title("Cumulative Vehicle Departures", color="white", fontsize=12)
ax5.tick_params(colors="white")
ax5.spines[:].set_color("#2a2f3e")

fig.suptitle(
    "Kathmandu Traffic Simulation — Input Data Overview\n"
    "FYP: TGN + RL Signal Control  |  APU  |  Pukar Chalishe NP069807",
    color="white", fontsize=14, y=0.98, fontweight="bold"
)

out1 = os.path.join(OUT_DIR, "overview.png")
plt.savefig(out1, dpi=150, bbox_inches="tight", facecolor=fig.get_facecolor())
print(f"Saved → {out1}")
plt.close()


# ════════════════════════════════════════════════════════════════════════════
# Figure 2 – 5-minute traffic flow heatmap by vehicle type
# ════════════════════════════════════════════════════════════════════════════
pivot = (
    df.groupby(["depart_bin", "type"])
      .size()
      .unstack(fill_value=0)
      .reindex(columns=list(vtypes.keys()), fill_value=0)
)

fig2, ax = plt.subplots(figsize=(14, 4))
fig2.patch.set_facecolor("#0e1117")
ax.set_facecolor("#0e1117")

im = ax.imshow(pivot.T.values, aspect="auto", cmap="YlOrRd",
               interpolation="nearest")
ax.set_yticks(range(len(pivot.columns)))
ax.set_yticklabels(pivot.columns, color="white", fontsize=10)
xtick_pos  = range(0, len(pivot), 4)
xtick_labs = [f"{int(pivot.index[i])}m" for i in xtick_pos]
ax.set_xticks(list(xtick_pos))
ax.set_xticklabels(xtick_labs, color="white", fontsize=8, rotation=45)
ax.set_xlabel("Simulation Time (5-min bins)", color="#aaa", fontsize=10)
ax.set_title("Traffic Flow Heatmap — Vehicles per 5-min Window by Type",
             color="white", fontsize=12, pad=10)
cbar = fig2.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
cbar.ax.yaxis.set_tick_params(color="white")
plt.setp(cbar.ax.yaxis.get_ticklabels(), color="white")
cbar.set_label("Vehicle count", color="white", fontsize=9)

out2 = os.path.join(OUT_DIR, "flow_heatmap.png")
plt.savefig(out2, dpi=150, bbox_inches="tight", facecolor=fig2.get_facecolor())
print(f"Saved → {out2}")
plt.close()


# ════════════════════════════════════════════════════════════════════════════
# Figure 3 – Vehicle type properties radar chart
# ════════════════════════════════════════════════════════════════════════════
categories = ["Max Speed\n(km/h)", "Length\n(m)", "Accel\n(m/s²)", "Decel\n(m/s²)"]
N = len(categories)
angles = np.linspace(0, 2 * np.pi, N, endpoint=False).tolist()
angles += angles[:1]

fig3, ax = plt.subplots(figsize=(7, 7), subplot_kw=dict(polar=True))
fig3.patch.set_facecolor("#0e1117")
ax.set_facecolor("#1a1f2e")

# Normalise each dimension to [0,1]
raw = {k: [v["max_speed"] * 3.6, v["length_m"], v["accel"], v["decel"]]
       for k, v in vtypes.items()}
maxv = [max(raw[k][i] for k in raw) for i in range(4)]

for vtype, vals in raw.items():
    norm = [v / m for v, m in zip(vals, maxv)] + [vals[0] / maxv[0]]
    color = COLORS.get(vtype, "#888")
    ax.plot(angles, norm, color=color, linewidth=2, label=vtype)
    ax.fill(angles, norm, color=color, alpha=0.12)

ax.set_xticks(angles[:-1])
ax.set_xticklabels(categories, color="white", fontsize=10)
ax.set_yticklabels([])
ax.spines["polar"].set_color("#2a2f3e")
ax.grid(color="#2a2f3e", linewidth=0.8)
ax.set_title("Vehicle Type Characteristics\n(normalised)", color="white",
             fontsize=12, pad=20)
ax.legend(loc="upper right", bbox_to_anchor=(1.35, 1.1),
          facecolor="#1a1f2e", labelcolor="white", edgecolor="#2a2f3e", fontsize=10)

out3 = os.path.join(OUT_DIR, "radar.png")
plt.savefig(out3, dpi=150, bbox_inches="tight", facecolor=fig3.get_facecolor())
print(f"Saved → {out3}")
plt.close()

print("\nAll done. Outputs saved to results/data_viz/")
