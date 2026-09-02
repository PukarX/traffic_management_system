"""Page 7 — All Report Figures"""
import streamlit as st
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from shared import inject_css, show_pngs, PLOTS_DIR, DEFENSE_DIR, DATA_VIZ, DIAGRAMS_DIR

st.set_page_config(page_title="All Figures · Kathmandu Smart Traffic",
                   page_icon="📁", layout="wide")
inject_css()

st.title("📁 All Report Figures")
st.markdown("Every generated figure from the project — evaluation results, system diagrams, and analysis.")

tab1, tab2, tab3, tab4 = st.tabs([
    "📊 Evaluation Results",
    "🛡️ Defense Figures",
    "📐 System Diagrams",
    "📈 Data Visualisations",
])

with tab1:
    st.markdown("**From `results/evaluation_plots/`** — policy comparison, arrivals, reward time-series")
    if not show_pngs(PLOTS_DIR, cols=2):
        st.info("No evaluation plots found. Run `python scripts/evaluate.py` first.")

with tab2:
    st.markdown("**From `results/defense/`** — corridor map, observation layout, ablation, action mask")
    if not show_pngs(DEFENSE_DIR, cols=2):
        st.info("No defense figures found. Run `python scripts/demo_defense.py` first.")

with tab3:
    st.markdown("**From `results/diagrams/`** — system architecture, TGNN, DFDs, use-case, sequence, class diagrams")
    if not show_pngs(DIAGRAMS_DIR, cols=2):
        st.info("No diagram PNGs found. Run `python scripts/generate_diagrams.py` first.")

with tab4:
    st.markdown("**From `results/data_viz/`** — flow heatmap, overview, radar charts")
    if not show_pngs(DATA_VIZ, cols=3):
        st.info("No data visualisation PNGs found.")
