import sqlite3
import pandas as pd
from datetime import datetime

DB_PATH = "traffic_results.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.executescript("""
    CREATE TABLE IF NOT EXISTS simulation_runs (
        run_id       INTEGER PRIMARY KEY AUTOINCREMENT,
        controller_type TEXT NOT NULL,
        started_at   DATETIME DEFAULT CURRENT_TIMESTAMP,
        duration_minutes INTEGER,
        notes        TEXT
    );

    CREATE TABLE IF NOT EXISTS step_metrics (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id          INTEGER REFERENCES simulation_runs(run_id),
        sim_time        REAL,
        intersection_id TEXT,
        avg_delay       REAL,
        queue_length    INTEGER,
        throughput      INTEGER,
        saturation      REAL,
        current_phase   TEXT
    );

    CREATE TABLE IF NOT EXISTS agent_decisions (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id          INTEGER REFERENCES simulation_runs(run_id),
        sim_time        REAL,
        intersection_id TEXT,
        action          INTEGER,
        reward          REAL,
        q_value         REAL
    );

    CREATE TABLE IF NOT EXISTS run_summary (
        run_id              INTEGER PRIMARY KEY REFERENCES simulation_runs(run_id),
        mean_delay          REAL,
        total_throughput    INTEGER,
        mean_queue          REAL,
        mean_saturation     REAL,
        improvement_vs_fixed REAL
    );
    """)
    conn.commit()
    conn.close()

def start_run(controller_type, duration_minutes=30, notes=""):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO simulation_runs (controller_type, duration_minutes, notes) VALUES (?,?,?)",
        (controller_type, duration_minutes, notes)
    )
    run_id = cur.lastrowid
    conn.commit()
    conn.close()
    return run_id

def log_step(run_id, sim_time, intersection_id, avg_delay,
             queue_length, throughput, saturation, current_phase):
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """INSERT INTO step_metrics
           (run_id, sim_time, intersection_id, avg_delay,
            queue_length, throughput, saturation, current_phase)
           VALUES (?,?,?,?,?,?,?,?)""",
        (run_id, sim_time, intersection_id, avg_delay,
         queue_length, throughput, saturation, current_phase)
    )
    conn.commit()
    conn.close()

# In Streamlit — read straight into pandas for charts
def get_comparison_df():
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql("""
        SELECT r.controller_type, s.mean_delay, s.total_throughput,
               s.mean_queue, s.improvement_vs_fixed
        FROM run_summary s
        JOIN simulation_runs r ON s.run_id = r.run_id
    """, conn)
    conn.close()
    return df