"""
app.py — entry point for the Kathmandu Smart Traffic multi-page dashboard.

Run:
    streamlit run dashboard/app.py
"""
import streamlit as st

pages = [
    st.Page("pages/1_overview.py",     title="Home & Key Results",       icon="🏠"),
    st.Page("pages/2_comparison.py",   title="Policy Comparison",         icon="📊"),
    st.Page("pages/3_training.py",     title="AI Training Progress",      icon="📈"),
    st.Page("pages/4_architecture.py", title="TGNN vs MLP",               icon="🔬"),
    st.Page("pages/5_failure.py",      title="Failure Analysis",          icon="⚠️"),
    st.Page("pages/6_system.py",       title="System Overview",           icon="🗺️"),
    st.Page("pages/7_figures.py",      title="All Figures",               icon="📁"),
]

pg = st.navigation(pages)

# Sidebar branding shown on all pages
with st.sidebar:
    st.markdown("""
<div style="text-align:center;padding:12px 0 8px">
  <div style="font-size:32px">🚦</div>
  <div style="font-size:15px;font-weight:800;color:#f8fafc">Kathmandu Smart Traffic</div>
  <div style="font-size:11px;color:#94a3b8;margin-top:2px;letter-spacing:0.05em;text-transform:uppercase">AI Signal Control · APU FYP</div>
</div>
""", unsafe_allow_html=True)
    st.divider()
    st.markdown("""
<div style="font-size:12px;color:#cbd5e1;line-height:1.8">
<b>Student:</b> Pukar Chalise<br>
<b>ID:</b> NP069807<br>
<b>Supervisor:</b> Mr Rajeev Poudel<br>
<b>Institution:</b> APU · 2026<br>
</div>
""", unsafe_allow_html=True)
    st.divider()
    st.caption("Select a page above to navigate.")

pg.run()
