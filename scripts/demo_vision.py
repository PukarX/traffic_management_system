"""
FYP Demo: Live traffic visualization with matplotlib.
Opens a window showing vehicles moving on Kathmandu's roads.
Works on macOS without XQuartz.
"""

import os, sys, time, argparse, subprocess, numpy as np, traci
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from env.sumo_env import CONFIG_FILE, NET_FILE

import matplotlib
matplotlib.use('WebAgg')
import matplotlib.pyplot as plt

VEHICLE_STYLES = {
    "motorcycle": ("#00cc00", 12, "o"),
    "car": ("#e00000", 20, "s"),
    "microbus": ("#0066ff", 28, "D"),
    "bus": ("#ff8800", 40, "^"),
    "tempo": ("#cc00cc", 18, "v"),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=None)
    parser.add_argument("--steps", type=int, default=300)
    parser.add_argument("--tls", type=int, default=10)
    args = parser.parse_args()

    model = None
    if args.model and os.path.exists(args.model):
        from stable_baselines3 import PPO
        model = PPO.load(args.model)

    import sumolib
    net = sumolib.net.readNet(NET_FILE)

    # Find focus area around first few TLS
    print("Finding traffic lights and roads...")
    all_tls = [tl.getID() for tl in net.getTrafficLights()][:args.tls]
    tls_edges = set()
    tls_x, tls_y = [], []
    for tls_id in all_tls:
        try:
            tl = net.getTL(tls_id)
            links = tl.getLinks()
            pts = []
            for link_group in links:
                lane = link_group[0]
                tls_edges.add(lane.getEdge().getID())
                shape = lane.getShape()
                if shape:
                    pts.append(shape[0])
            if pts:
                tls_x.append(sum(p[0] for p in pts) / len(pts))
                tls_y.append(sum(p[1] for p in pts) / len(pts))
        except:
            pass

    print(f"Focus area: {len(tls_edges)} edges, {len(all_tls)} traffic lights")

    # Get road network shapes
    road_xs, road_ys = [], []
    for eid in tls_edges:
        try:
            edge = net.getEdge(eid)
            shape = edge.getShape()
            if len(shape) >= 2:
                for i in range(len(shape) - 1):
                    road_xs.extend([shape[i][0], shape[i+1][0], None])
                    road_ys.extend([shape[i][1], shape[i+1][1], None])
        except:
            pass

    # Set bounds
    xs_all = [x for x in road_xs if x is not None]
    ys_all = [y for y in road_ys if y is not None]
    if xs_all:
        margin = max(max(xs_all) - min(xs_all), max(ys_all) - min(ys_all)) * 0.2
        x_min, x_max = min(xs_all) - margin, max(xs_all) + margin
        y_min, y_max = min(ys_all) - margin, max(ys_all) + margin
    else:
        x_min, x_max, y_min, y_max = 0, 1000, 0, 1000

    # Setup env
    from env.sumo_env import KathmanduTrafficEnv
    env = KathmanduTrafficEnv(tls_ids=None)
    env.tls_ids = env.tls_ids[:args.tls]
    env.n_tls = len(env.tls_ids)
    env.close()

    # Start SUMO
    port = 54030
    proc = subprocess.Popen(["sumo", "-c", CONFIG_FILE, "--remote-port", str(port),
                             "--no-step-log", "--no-warnings", "true", "--seed", "42",
                             "--end", str(args.steps * 5 + 100)])
    for attempt in range(60):
        time.sleep(0.5)
        try:
            traci.init(port)
            break
        except Exception:
            if attempt == 59:
                proc.kill()
                return

    for tls_id in env.tls_ids:
        if tls_id in traci.trafficlight.getIDList():
            traci.trafficlight.setPhase(tls_id, 0)

    # Setup plot
    plt.ion()
    fig, (ax_road, ax_stats) = plt.subplots(1, 2, figsize=(15, 8),
                                             gridspec_kw={'width_ratios': [2.2, 1]})
    fig.canvas.manager.set_window_title("Kathmandu Smart Traffic — RL Demo")

    ax_road.set_xlim(x_min, x_max)
    ax_road.set_ylim(y_min, y_max)
    ax_road.set_aspect('equal')
    ax_road.axis('off')
    ax_road.set_title("Kathmandu Traffic — Live", fontsize=14, fontweight='bold')

    # Draw roads
    ax_road.plot(road_xs, road_ys, '-', color='#555555', linewidth=1.5, alpha=0.6, zorder=1)

    # Draw TLS
    tls_plot = ax_road.scatter(tls_x, tls_y, c='#ffdd00', s=120, marker='o',
                                edgecolors='black', linewidths=2, zorder=5,
                                label="Traffic Light")

    # Vehicle scatter plots (one per type)
    vehicle_plots = {}
    for vtype, (color, size, marker) in VEHICLE_STYLES.items():
        plot = ax_road.scatter([], [], c=color, s=size, marker=marker,
                                alpha=0.8, zorder=10, label=vtype.capitalize())
        vehicle_plots[vtype] = plot

    ax_road.legend(loc='upper right', fontsize=8)

    # Stats panel
    ax_stats.axis('off')
    ax_stats.set_title("Live Statistics", fontsize=14, fontweight='bold')
    stats_box = ax_stats.text(0.08, 0.92, '', transform=ax_stats.transAxes,
                               fontsize=12, verticalalignment='top',
                               fontfamily='monospace', linespacing=1.5)

    plt.tight_layout()

    # Run simulation
    step = 0
    while step < args.steps:
        obs = []
        for tls_id in env.tls_ids:
            tls_obs = []
            if tls_id in traci.trafficlight.getIDList():
                lanes = traci.trafficlight.getControlledLanes(tls_id)
                lanes = list(dict.fromkeys(lanes))[:env.lanes_per_tls]
            for lane in lanes:
                tls_obs.extend([
                    min(traci.lane.getLastStepHaltingNumber(lane) / 50.0, 1.0),
                    min(traci.lane.getWaitingTime(lane) / 300.0, 1.0),
                    min(traci.lane.getLastStepVehicleNumber(lane) / 100.0, 1.0),
                    min(traci.lane.getLastStepMeanSpeed(lane) / 14.0, 1.0),
                ])
            while len(tls_obs) < env.lanes_per_tls * 4:
                tls_obs.append(0.0)
            obs.extend(tls_obs[:env.lanes_per_tls * 4])
        obs = np.array(obs, dtype=np.float32)

        if model:
            action, _ = model.predict(obs, deterministic=True)
        else:
            action = [np.random.randint(0, env.n_phases) for _ in env.tls_ids]

        for i, tls_id in enumerate(env.tls_ids):
            if tls_id in traci.trafficlight.getIDList():
                n_phases = len(traci.trafficlight.getAllProgramLogics(tls_id)[0].phases)
                traci.trafficlight.setPhase(tls_id, int(action[i]) % n_phases)

        for _ in range(5):
            traci.simulationStep()
        step += 1

        # Update visuals every 2 steps
        if step % 2 == 0:
            vehicles = traci.vehicle.getIDList()
            vtype_positions = {vt: [[], []] for vt in VEHICLE_STYLES}
            counts = {vt: 0 for vt in VEHICLE_STYLES}

            for vid in vehicles:
                try:
                    vt = traci.vehicle.getTypeID(vid)
                    pos = traci.vehicle.getPosition(vid)
                    if vt in vtype_positions and vt in counts:
                        vtype_positions[vt][0].append(pos[0])
                        vtype_positions[vt][1].append(pos[1])
                        counts[vt] += 1
                except:
                    pass

            total = sum(counts.values())
            for vt, plot in vehicle_plots.items():
                xs = vtype_positions[vt][0]
                ys = vtype_positions[vt][1]
                if xs:
                    plot.set_offsets(np.column_stack([xs, ys]))
                else:
                    plot.set_offsets(np.empty((0, 2)))

            # Stats text
            total_wait = sum(-traci.lane.getWaitingTime(l) for tls_id in env.tls_ids
                             if tls_id in traci.trafficlight.getIDList()
                             for l in set(traci.trafficlight.getControlledLanes(tls_id))) / 1000
            mean_speed = 0
            if vehicles:
                speeds = [traci.vehicle.getSpeed(v) for v in vehicles[:50]]
                mean_speed = sum(speeds) / len(speeds) if speeds else 0

            arrived = traci.simulation.getArrivedNumber()
            time_s = step * 5
            minutes = time_s // 60
            seconds = time_s % 60

            stats_text = (
                f"{'TIME':^28}\n"
                f"{'─'*28}\n"
                f"  Sim Time:  {minutes:02d}:{seconds:02d}\n"
                f"  Step:      {step}/{args.steps}\n"
                f"\n"
                f"{'VEHICLES':^28}\n"
                f"{'─'*28}\n"
                f"  Total:     {total:>6}\n"
                f"  Mcycle:    {counts['motorcycle']:>4}  (GREEN)\n"
                f"  Car:       {counts['car']:>4}  (RED)\n"
                f"  Microbus:  {counts['microbus']:>4}  (BLUE)\n"
                f"  Bus:       {counts['bus']:>4}  (ORANGE)\n"
                f"  Tempo:     {counts['tempo']:>4}  (PURPLE)\n"
                f"\n"
                f"{'TRAFFIC':^28}\n"
                f"{'─'*28}\n"
                f"  Speed:     {mean_speed:>6.1f} m/s\n"
                f"  Wait:      {total_wait:>6.1f} s\n"
                f"  Arrived:   {arrived:>6}\n"
                f"\n"
                f"{'AGENT':^28}\n"
                f"{'─'*28}\n"
                f"  {'PPO' if model else 'Random':>10}\n"
                f"  TLS: {len(env.tls_ids)} controlled"
            )
            stats_box.set_text(stats_text)

            fig.canvas.draw_idle()
            plt.pause(0.005)

    print(f"\nDone! {step} steps")
    traci.close()
    proc.kill()
    plt.ioff()
    plt.show()


if __name__ == "__main__":
    main()
