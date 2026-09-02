import re

with open('scripts/dashboard.html', 'r') as f:
    content = f.read()

# 1. Google Maps
content = content.replace(
    "L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {\n  attribution:'&copy; <a href=\"https://www.openstreetmap.org/copyright\">OpenStreetMap</a> contributors',\n  maxZoom:19\n}).addTo(map);",
    "L.tileLayer('https://{s}.google.com/vt/lyrs=m&x={x}&y={y}&z={z}', {\n  maxZoom: 20,\n  subdomains: ['mt0', 'mt1', 'mt2', 'mt3'],\n  attribution: 'Map data &copy; <a href=\"https://www.google.com/maps\">Google</a>'\n}).addTo(map);"
)

# 2. CSS (Green Wave & AI Safety)
css_addition = """
.nav-btn:hover { color: var(--text); }
.nav-btn.active { color: var(--blue); border-bottom-color: var(--blue); }

/* ── GREEN WAVE TRACKER ─────────────────────────────────────── */
.wave-container {
  display: flex; justify-content: space-between; align-items: flex-start;
  background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
  padding: 16px 12px; margin-bottom: 24px; position: relative;
}
.wave-line {
  position: absolute; top: 26px; left: 8%; right: 8%; height: 4px;
  background: var(--surface2); z-index: 1; border-radius: 2px;
}
.wave-node {
  display: flex; flex-direction: column; align-items: center; z-index: 2; width: 16%;
}
.wave-light {
  width: 20px; height: 20px; border-radius: 50%; border: 3px solid var(--surface);
  background: var(--surface2); transition: background 0.3s, box-shadow 0.3s;
  margin-bottom: 8px;
}
.wave-light.green { background: #22c55e; box-shadow: 0 0 12px #22c55e; }
.wave-light.red { background: #ef4444; box-shadow: 0 0 12px #ef4444; }
.wave-name {
  font-size: 9px; font-weight: 700; color: var(--text2); text-align: center; text-transform: uppercase;
}
"""
content = content.replace(".nav-btn:hover { color: var(--text); }\n.nav-btn.active { color: var(--blue); border-bottom-color: var(--blue); }", css_addition)

safety_btn_css = """
  #sys-status:hover { transform: scale(1.05); }

  .safety-btn {
    background: var(--red); color: white; border: none; border-radius: 20px;
    padding: 6px 14px; font-weight: 700; font-size: 11px; cursor: pointer;
    margin-left: 12px; transition: transform 0.2s, background 0.2s;
  }
  .safety-btn:hover { background: #b91c1c; transform: scale(1.05); }
  .safety-btn.active { background: var(--green); }
  .safety-btn.active:hover { background: #16a34a; }
"""
content = content.replace("/* ── NAVIGATION ─────────────────────────────────────────────── */", safety_btn_css + "\n/* ── NAVIGATION ─────────────────────────────────────────────── */")

# 3. HTML (Green Wave Nav)
nav_addition = """
      <div id="panel-nav">
        <button class="nav-btn active" onclick="scrollToSec('sec-wave', this)">Green Wave</button>
        <button class="nav-btn" onclick="scrollToSec('sec-overview', this)">Overview</button>
"""
content = content.replace('      <div id="panel-nav">\n        <button class="nav-btn active" onclick="scrollToSec(\'sec-overview\', this)">Overview</button>', nav_addition)

# 4. HTML (AI Safety Button)
sys_pill_old = """    <div id="sys-pill" class="ok">
      <div id="sys-dot" class="pulse"></div>
      <span id="sys-label">AI Running</span>
    </div>"""
sys_pill_new = """    <div style="display:flex; align-items:center;">
      <div id="sys-status" class="status-pill active" style="display:flex;align-items:center;gap:7px;padding:6px 14px;border-radius:20px;border:1px solid;font-size:12px;font-weight:700;">
        <div id="sys-dot" class="pulse"></div>
        <span id="sys-label">AI Running</span>
      </div>
      <button id="ai-safety-btn" class="safety-btn" onclick="toggleGlobalAI()">
        🚨 AI Safety Override
      </button>
    </div>"""
content = content.replace(sys_pill_old, sys_pill_new)
content = content.replace("document.getElementById('sys-pill')", "document.getElementById('sys-status')")

# 5. HTML (Green Wave Container)
wave_container = """
        <!-- ─── GREEN WAVE TRACKER ────────────────────────── -->
        <div id="sec-wave">
          <div class="sec-head">🌊 Green Wave Demonstration Route</div>
          <div style="font-size:11px; color:var(--text3); margin:4px 0 12px 0; line-height: 1.4;">
            Tracking the core route from Koteshwor into the city (Tripureshwor). The AI attempts to synchronize these sequential lights to let platoons pass without stopping.
          </div>
          <div class="wave-container" id="wave-container">
            <!-- populated by JS -->
          </div>
        </div>

        <!-- ─── KPI CARDS ─────────────────────────────────── -->"""
content = content.replace("        <!-- ─── KPI CARDS ─────────────────────────────────── -->", wave_container)


# 6. JS (Toggle & Render)
js_addition = """
function scrollToSec(id, btn) {
  const el = document.getElementById(id);
  const scroll = document.getElementById('panel-scroll');
  if (el && scroll) {
    scroll.scrollTo({ top: el.offsetTop - 20, behavior: 'smooth' });
  }
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
}

let globalDisabled = false;
function toggleGlobalAI() {
  globalDisabled = !globalDisabled;
  const state = globalDisabled ? 'manual' : 'ai';
  fetch(`http://localhost:8888/api/override?tls_id=ALL&state=${state}`).catch(e => console.error(e));
  
  const btn = document.getElementById('ai-safety-btn');
  const status = document.getElementById('sys-status');
  const label = document.getElementById('sys-label');
  
  if (globalDisabled) {
    btn.innerHTML = '✅ Resume AI Control';
    btn.classList.add('active');
    status.classList.remove('active');
    label.innerText = 'AI Overridden';
  } else {
    btn.innerHTML = '🚨 AI Safety Override';
    btn.classList.remove('active');
    status.classList.add('active');
    label.innerText = 'AI Running';
  }
}

function renderGreenWave() {
  const waveJunctions = [
    { id: "5", name: "Koteshwor" },
    { id: "6", name: "Tinkune" },
    { id: "7", name: "Baneshwor" },
    { id: "8", name: "Maitighar" },
    { id: "9", name: "Thapathali" },
    { id: "10", name: "Tripureshwor" },
  ];
  
  const container = document.getElementById('wave-container');
  if (!container) return;
  
  let html = `<div class="wave-line"></div>`;
  waveJunctions.forEach(j => {
    const jd = juncData[j.id];
    const isGreen = jd ? jd.is_green : false;
    const colorClass = isGreen ? 'green' : 'red';
    
    html += `
      <div class="wave-node">
        <div class="wave-light ${colorClass}"></div>
        <div class="wave-name">${j.name}</div>
      </div>
    `;
  });
  
  container.innerHTML = html;
}
"""
content = re.sub(r'function scrollToSec\(id, btn\) \{[\s\S]*?btn\.classList\.add\(\'active\'\);\n\}', js_addition, content)


# 7. JS (juncData)
content = content.replace("let juncData  = {};  // key -> {name, wait, halted, vehicles, speed, phase, stalled, tls_id, disabled}", "let juncData  = {};  // key -> {name, wait, halted, vehicles, speed, phase, is_green, stalled, tls_id, disabled}")
content = content.replace("phase   : loc.phase   || '',\n        stalled : loc.stalled || false,\n        tls_id  : loc.tls_id  || '',\n        disabled: (data.disabled_tls || []).includes(loc.tls_id),", "phase   : loc.phase   || '',\n        is_green: loc.is_green|| false,\n        stalled : loc.stalled || false,\n        tls_id  : loc.tls_id  || '',\n        disabled: (data.disabled_tls || []).includes(loc.tls_id) || (data.disabled_tls || []).includes('ALL'),")

# 8. JS (render calls)
content = content.replace("    // Junction list\n    renderJunctionList();", "    // Junction list & Green Wave\n    renderJunctionList();\n    renderGreenWave();")

with open('scripts/dashboard.html', 'w') as f:
    f.write(content)
