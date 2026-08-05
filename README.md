# Kathmandu Smart Traffic Control System

A reinforcement learning-based traffic signal control system for Kathmandu, Nepal, using SUMO for simulation and Stable Baselines3 PPO for optimization.

## Overview

This system demonstrates intelligent traffic light control across 10 major Kathmandu intersections using:
- **SUMO 1.27.1** - Microscopic traffic simulation
- **Stable Baselines3** - PPO reinforcement learning algorithm
- **Gymnasium** - RL environment interface
- **TraCI** - Python interface to SUMO

### Key Features
- Realistic Kathmandu road network (307.6 MB, ~15,000 nodes, ~35,000 edges)
- 113,816 vehicle routes (realistic peak: 360K veh/hr) with 5 vehicle types (motorcycle, car, microbus, bus, tempo)
- 10 controlled traffic light intersections in central Kathmandu
- Real-time web dashboard with per-location metrics
- SUMO-GUI visualization

### Controlled Intersections
| ID | Zone | Name | Road |
|----|------|------|------|
| 0 | Kathmandu | Lal Darbar Marg | Kamal Pokhari |
| 1 | Kathmandu | Tripureshwor | Tripureshwor Chowk |
| 2 | Kathmandu | Kumari Marg | Tripureshwor |
| 3 | Kathmandu | Uttar Dhoka | Near Durbar Square |
| 4 | Kathmandu | Sinamangal | Airport Area |
| 5 | Bhaktapur | Lokanthali | Nirwachan Chowk |
| 6 | Bhaktapur | Lokanthali West | Nirwachan Chowk |
| 7 | Lalitpur | Mitra Marg | Lalitpur City |
| 8 | Kathmandu | Buddhanagar | Buddhanagar |
| 9 | Kathmandu | Ganga Devi Marg | Buddhanagar |

## Setup

### Prerequisites
- macOS or Linux (tested on macOS M5 Air, Python 3.14.5)
- Homebrew (for SUMO installation on macOS)
- 8GB+ RAM (16GB recommended for training)

### Installation

```bash
# Clone the repository
git clone <repository-url>
cd smart-traffic-kathmandu

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install Python dependencies
pip install -r requirements.txt

# Install SUMO (macOS)
brew install sumo

# Verify SUMO installation
sumo --version
```

### Requirements

```text
# requirements.txt
eclipse-sumo==1.27.1
traci
sumolib
stable-baselines3
gymnasium
torch
numpy
psutil
```

## Usage

### Quick Demo (Web Dashboard)

```bash
# Start the web dashboard with the trained model
source venv/bin/activate
python3 scripts/demo_web.py --model results/models/ppo_kathmandu_final.zip

# Open your browser to: http://localhost:8888
```

**Dashboard Features:**
- Real-time Leaflet map of Kathmandu (dark basemap) with live vehicle movements
- Plain-language "How it works" explainer (Watch → Decide → Act)
- System architecture panel (Simulator → Observation → PPO → Signals)
- Speed-based vehicle coloring (red = stopped, yellow = slow, green = flowing) with motion trails
- Per-location metrics for each intersection (queue, wait time, vehicle count, speed)
- Live TLS congestion indicators (markers grow/glow red when queues are heavy)
- Live sparkline charts (wait time & vehicles over time)
- KPI cards + summary stats

**Optional: traditional baseline for comparison research**
```bash
# Launch the AI dashboard with a parallel fixed-time signal baseline
python3 scripts/demo_web.py --model results/models/ppo_kathmandu_final.zip --compare
python3 scripts/demo_trad.py   # (or launched automatically by --compare)
```

**Command-line options:**
```
--model PATH      Path to trained model (.zip)
--steps N         Number of simulation steps (default: 3600 = 30 minutes)
--tls N          Number of traffic lights to control (default: 10)
--port N         Web server port (default: 8888)
--traciport N    TraCI port (auto-selected if not specified)
--compare        Also launch the traditional fixed-time baseline (port 8890)
```

### SUMO-GUI Visualization

```bash
# Visualize the simulation in SUMO's GUI
source venv/bin/activate
python3 scripts/visualize_sumo.py
```

**Controls:**
- **Play/Pause**: Spacebar
- **Zoom**: Scroll wheel
- **Pan**: Click + drag
- **Speed**: +/- keys
- **Close**: Close the window to stop

### Training

#### Short Training (20 minutes, 50K steps)
```bash
source venv/bin/activate
python3 scripts/train_local.py
```

#### Full Training (40-60 minutes, 150K steps)
```bash
source venv/bin/activate
python3 scripts/train_city.py
```

**Training Features:**
- Periodic checkpointing every 10,000 steps
- Automatic checkpoint on interrupt (Ctrl+C)
- Progress logging every 500 steps

**Output:**
- Model saved to: `results/models/ppo_kathmandu_city_v1.zip`
- Checkpoints: `results/models/ppo_kathmandu_city_checkpoint_{N}.zip`

#### Training with DummyVecEnv (Original Approach)

> **Note**: This approach has subprocess issues on some systems. Use `train_city.py` or `train_local.py` instead.

```bash
source venv/bin/activate
python3 scripts/train.py --city --timesteps 50000
```

**Options:**
```
--timesteps N    Total training timesteps (default: 500,000)
--resume PATH    Continue training from existing model
--city           Use city TLS (default: first 10 TLS)
```

## Project Structure

```
.
├── env/
│   └── sumo_env.py          # RL environment
├── scripts/
│   ├── demo_web.py          # Web dashboard server
│   ├── visualize_sumo.py    # SUMO-GUI visualizer
│   ├── train.py             # Original training (DummyVecEnv)
│   ├── train_city.py        # City TLS training (manual loop, recommended)
│   ├── train_local.py       # Local training (shorter)
│   └── generate_routes.py   # Route generation
├── data/
│   ├── kathmandu.net.xml    # Road network (307.6 MB)
│   ├── kathmandu.rou.xml    # Vehicle routes
│   └── kathmandu.sumocfg    # Simulation config
├── results/
│   └── models/
│       ├── ppo_kathmandu_final.zip      # Trained model (407K)
│       └── ppo_kathmandu_city_v1.zip     # City model (if trained)
├── colab_train_final.ipynb # Colab notebook
└── README.md
```

## Configuration

### Simulation Configuration

Edit `data/kathmandu.sumocfg` to change simulation parameters:

```xml
<configuration>
  <time>
    <begin value="0"/>
    <end value="7200"/>      <!-- 2 hours simulated time (realistic peak) -->
    <step-length value="1"/>
  </time>
  <processing>
    <ignore-route-errors value="true"/>
    <time-to-teleport value="-1"/>
    <waiting-time-memory value="1000"/>
  </processing>
</configuration>
```

### Environment Configuration

Edit `env/sumo_env.py` to change RL parameters:

```python
DELTA_TIME = 5      # seconds per action step
MIN_GREEN = 10      # minimum green time in seconds
MAX_STEPS = 7200    # 2 hour simulation
```

### Training Configuration

Edit `scripts/train_city.py` to change training parameters:

```python
N_STEPS = 2048      # Rollout length
BATCH_SIZE = 64     # Mini-batch size
N_EPOCHS = 10       # Optimization epochs
LR = 3e-4           # Learning rate
GAMMA = 0.99        # Discount factor
TOTAL_TIMESTEPS = 150_000  # Total training steps
CHECKPOINT_FREQ = 10_000  # Checkpoint every N steps
```

## Google Colab

For training on Google Colab (recommended for long training sessions):

1. **Upload network file to Google Drive:**
   - Go to https://drive.google.com
   - Click **New → File upload**
   - Select `data/kathmandu.net.xml` from your local machine
   - Wait for upload to complete (~308MB)

2. **Open the Colab notebook:**
   - Open `colab_train_final.ipynb` in Colab
   - Or upload it to Colab via **File → Upload notebook**

3. **Run the notebook:**
   - Execute cells in order
   - Cell 1: Install SUMO and dependencies (~2-3 minutes)
   - Cell 2: Verify SUMO installation
   - Cell 3: Mount Google Drive
   - Cell 4: Copy network file
   - Cell 5-8: Generate routes and train

**Important Notes for Colab:**
- Uses `apt-get install sumo` (not `pip install eclipse-sumo`)
- Training is CPU-bound (SUMO simulation), GPU provides minimal benefit
- Expected speed: ~0.17-0.2 steps/sec
- 50K steps takes ~40-60 minutes

## RL Agent Design

### Observation Space
- **Dimensions**: 160 (10 TLS × 4 lanes × 4 metrics)
- **Metrics per lane**:
  1. Halting vehicles / 50 (normalized 0-1)
  2. Waiting time / 300 (normalized 0-1)
  3. Vehicle count / 100 (normalized 0-1)
  4. Mean speed / 14 m/s (normalized 0-1)

### Action Space
- **Type**: MultiDiscrete([4,4,4,4,4,4,4,4,4,4])
- **Meaning**: Phase selection (0-3) for each of 10 traffic lights

### Reward Function
```python
# Minimize total waiting time across all controlled lanes
reward = -total_waiting_time / 1000
```

## Performance Metrics

### Model Performance (ppo_kathmandu_final.zip)
| Metric | Value | Baseline (Random) |
|--------|-------|-------------------|
| Average Speed | 20-31 km/h | 15-20 km/h |
| Total Waiting Time | ~4,500s | ~8,000s |
| Vehicle Throughput | ~7,777 vehicles | ~5,000 vehicles |
| Halting Vehicles | 48-120 | 80-150 |
| Reward | -4.5 to -26.3 | -15 to -40 |

### Training Performance
| Metric | Value |
|--------|-------|
| Simulation FPS | 4-5 FPS |
| Training speed | ~0.17-0.2 steps/sec |
| 50K steps time | ~40-60 minutes |
| 100K steps time | ~80-120 minutes |

**Note**: Training is SUMO/TraCI-bound, not GPU-bound. Each RL step requires ~200 TraCI calls, which is the primary bottleneck.

## Troubleshooting

### Common Issues

**1. TraCI port conflicts**
```bash
# Clean up stale processes
pkill -f "sumo"
pkill -f "demo_web"
pkill -f "train"
```

**2. Model not loading**
```bash
# Verify model exists
ls -lh results/models/*.zip

# Verify model path is correct
python3 -c "from stable_baselines3 import PPO; model = PPO.load('results/models/ppo_kathmandu_final.zip'); print('Model loaded')"
```

**3. SUMO not found**
```bash
# Verify SUMO_HOME is set
echo $SUMO_HOME

# Verify sumo binary exists
which sumo
```

**4. Web dashboard not showing map**
```bash
# This was fixed - ensure you're using the latest demo_web.py
# The fix: get_roads_json() now returns ALL network edges, not just TLS edges
```

### Debug Mode

Enable verbose output for debugging:
```bash
# For training
python3 scripts/train_city.py 2>&1 | tee train.log

# For dashboard
python3 scripts/demo_web.py --model results/models/ppo_kathmandu_final.zip --steps 100 2>&1 | tee dashboard.log
```

## Cleanup

### Kill All Processes
```bash
# Kill SUMO processes
pkill -f "sumo"

# Kill Python processes
pkill -f "demo_web"
pkill -f "train"
pkill -f "visualize_sumo"
```

### Remove Generated Files
```bash
# Remove temporary files
rm -f data/trips.xml data/rou.xml tripinfo.xml

# Remove old models (keep only the best)
ls -t results/models/*.zip | tail -n +6 | xargs rm -f
```

## Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/your-feature`)
3. Commit your changes (`git commit -am 'Add some feature'`)
4. Push to the branch (`git push origin feature/your-feature`)
5. Open a Pull Request

## License

This project is licensed under the MIT License.

## References

- **SUMO**: https://www.eclipse.org/sumo
- **Stable Baselines3**: https://stable-baselines3.readthedocs.io
- **PPO Paper**: Schulman et al., "Proximal Policy Optimization Algorithms" (2017)
- **Kathmandu Traffic Study**: JICA Kathmandu Valley Traffic Study (2020)
- **DoTM**: Department of Transport Management, Nepal
- **KMC**: Kathmandu Metropolitan City

## Contact

For questions or issues, please open a GitHub issue.
# traffic_management_system
