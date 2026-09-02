import re

with open('scripts/dashboard.html', 'r') as f:
    content = f.read()

# 1. Add Google Fonts
head_start = "<head>"
google_fonts = """<head>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;600;700;800&display=swap" rel="stylesheet">"""
content = content.replace(head_start, google_fonts)

# 2. Update Typography and Backgrounds (Glassmorphism)
old_body = "body { font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;\n       background:#0d1117; color:#e6edf3; height:100vh; overflow:hidden; }"
new_body = """
:root {
  --bg-gradient: linear-gradient(135deg, #09090e 0%, #111424 100%);
  --glass-bg: rgba(17, 20, 36, 0.7);
  --glass-border: rgba(255, 255, 255, 0.08);
  --accent-cyan: #00f2fe;
  --accent-blue: #4facfe;
  --text-main: #e2e8f0;
  --text-muted: #94a3b8;
  --font-family: 'Outfit', sans-serif;
}
body { 
    font-family: var(--font-family);
    background: var(--bg-gradient); 
    color: var(--text-main); 
    height: 100vh; 
    overflow: hidden; 
}
"""
content = content.replace(old_body, new_body)

# Replace old colors with CSS variables
content = content.replace("#0d1117", "var(--glass-bg)")
content = content.replace("#161b22", "var(--glass-bg)")
content = content.replace("#30363d", "var(--glass-border)")
content = content.replace("#21262d", "var(--glass-border)")
content = content.replace("#e6edf3", "var(--text-main)")
content = content.replace("#c9d1d9", "var(--text-main)")
content = content.replace("#8b949e", "var(--text-muted)")
content = content.replace("#58a6ff", "var(--accent-blue)")

# Add backdrop-filter to Sidebar and UI elements
content = content.replace("#sidebar { width:430px; background:var(--glass-bg);", "#sidebar { width:430px; background:var(--glass-bg); backdrop-filter: blur(16px); -webkit-backdrop-filter: blur(16px);")
content = content.replace(".explain { background:var(--glass-bg);", ".explain { background:var(--glass-bg); backdrop-filter: blur(8px);")
content = content.replace(".kpi-card { background:var(--glass-bg);", ".kpi-card { background:rgba(0,0,0,0.4); backdrop-filter: blur(8px);")
content = content.replace(".arch { background:var(--glass-bg);", ".arch { background:rgba(0,0,0,0.4); backdrop-filter: blur(8px);")

# Update Tab Buttons for better hover effects
tab_css = """#tabs button { background:transparent; border:none; color:var(--text-muted); font-size:12px; font-weight:600;
               padding:6px 12px; border-radius:8px; cursor:pointer; transition: all 0.3s ease; }
#tabs button:hover { color: var(--text-main); background: rgba(255,255,255,0.05); }
#tabs button.active { background: linear-gradient(90deg, var(--accent-blue), var(--accent-cyan)); color: #fff; box-shadow: 0 4px 15px rgba(79,172,254,0.4); }"""
content = re.sub(r'#tabs button \{.*?#tabs button\.active \{.*?\}', tab_css, content, flags=re.DOTALL)

# Pulse Animation
pulse_css = """
@keyframes softPulse {
  0% { box-shadow: 0 0 0 0 rgba(79,172,254, 0.4); }
  70% { box-shadow: 0 0 0 10px rgba(79,172,254, 0); }
  100% { box-shadow: 0 0 0 0 rgba(79,172,254, 0); }
}
#sys-dot.pulse { animation: softPulse 2s infinite; }
"""
content = content.replace("/* ===== SIDEBAR ===== */", pulse_css + "\n/* ===== SIDEBAR ===== */")

with open('scripts/dashboard.html', 'w') as f:
    f.write(content)
