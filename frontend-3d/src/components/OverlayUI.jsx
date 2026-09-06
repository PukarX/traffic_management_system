import { useMemo, useRef, useState } from 'react';
import { C, panelStyle, mono, LAMP, signalColor } from '../theme';

/* ---------- small building blocks ---------- */

function Sparkline({ values = [], color = C.blue, width = 68, height = 20 }) {
  if (!values || values.length < 2) return <svg width={width} height={height} aria-hidden />;
  const max = Math.max(...values, 1);
  const pts = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * width;
      const y = height - (v / max) * (height - 3) - 1.5;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(' ');
  return (
    <svg width={width} height={height} style={{ display: 'block' }} aria-hidden>
      <polyline points={pts} fill="none" stroke={color} strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  );
}

function Stat({ label, value, unit, accent = C.text, hint }) {
  return (
    <div style={{ background: 'rgba(255,255,255,0.03)', border: `1px solid ${C.border}`, borderRadius: 14, padding: '12px 14px' }}>
      <div style={{ fontSize: 10, letterSpacing: 1, textTransform: 'uppercase', color: C.faint, marginBottom: 6 }}>{label}</div>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 4 }}>
        <span style={{ fontSize: 24, fontWeight: 800, color: accent, fontFamily: mono }}>{value}</span>
        {unit && <span style={{ fontSize: 12, color: C.dim }}>{unit}</span>}
      </div>
      {hint && <div style={{ fontSize: 10, color: C.faint, marginTop: 4 }}>{hint}</div>}
    </div>
  );
}

function StatusDot({ color, pulse }) {
  return (
    <span style={{
      width: 8, height: 8, borderRadius: '50%', background: color,
      boxShadow: `0 0 0 3px ${color}22${pulse ? ', 0 0 10px ' + color : ''}`,
      display: 'inline-block', flexShrink: 0,
    }} />
  );
}

/* Vertical R / A / G lamp stack — the lit lamp matches `signal`. */
function LampStack({ signal }) {
  const lit = signal === 'yellow' ? 'amber' : signal || 'red';
  const dot = (which) => {
    const on = lit === which;
    const col = on ? LAMP[which] : LAMP.off;
    return (
      <span key={which} style={{
        width: 9, height: 9, borderRadius: '50%', background: col,
        boxShadow: on ? `0 0 8px ${col}` : 'none',
      }} />
    );
  };
  return (
    <div style={{
      display: 'flex', flexDirection: 'column', gap: 4, alignItems: 'center',
      padding: '5px 4px', borderRadius: 7, background: '#0c1017',
      border: `1px solid ${C.border}`,
    }}>
      {['red', 'amber', 'green'].map(dot)}
    </div>
  );
}

function InflowSlider({ idx, initial, apiBase }) {
  const [val, setVal] = useState(() => Math.round(initial ?? 0));
  const last = useRef(0);
  const send = (v) => fetch(`${apiBase}/api/inflow?tls_id=${idx}&rate=${v}`).catch(() => {});
  const onChange = (e) => {
    const v = Number(e.target.value);
    setVal(v);
    const now = Date.now();
    if (now - last.current > 150) { last.current = now; send(v); }
  };
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 6 }}>
      <span style={{ fontSize: 9, color: C.faint, letterSpacing: 0.5, flexShrink: 0 }}>INFLOW</span>
      <input
        type="range" min={0} max={60} step={1} value={val}
        onChange={onChange} onMouseUp={() => send(val)} onTouchEnd={() => send(val)}
        style={{ flex: 1, accentColor: C.cyan, height: 3 }}
      />
      <span style={{ fontSize: 10, color: val > 0 ? C.cyan : C.faint, fontFamily: mono, width: 44, textAlign: 'right' }}>
        {val}/min
      </span>
    </div>
  );
}

/* ---------- main overlay ---------- */

export default function OverlayUI({ data, status = 'connecting', apiBase = 'http://localhost:8888' }) {
  const stats = data?.stats || {};
  const disabledList = data?.disabled_tls || [];
  const globalDisabled = disabledList.includes('ALL');
  const activeStalls = data?.active_stalls || {};
  const inflow = data?.inflow || {};

  const denom = stats.corridor_vehicles || stats.total_vehicles || 0;
  const avgDelay = denom > 0 ? Math.round((stats.wait || 0) / denom) : 0;
  const speedKmh = stats.speed != null ? Math.round(stats.speed * 3.6) : 0;
  const progress = Math.min(100, Math.max(0, stats.progress || 0));

  const junctions = useMemo(() => {
    const locs = data?.locations || {};
    return Object.entries(locs)
      .map(([k, v]) => ({ key: k, idx: Number(k), ...v }))
      .sort((a, b) => a.idx - b.idx);
  }, [data]);

  const toggleGlobal = () => {
    const next = globalDisabled ? 'ai' : 'manual';
    fetch(`${apiBase}/api/override?tls_id=ALL&state=${next}`).catch(console.error);
  };

  const conn =
    status === 'live' ? { color: C.green, label: 'LIVE', pulse: true }
      : status === 'offline' ? { color: C.red, label: 'OFFLINE', pulse: false }
        : { color: C.amber, label: 'CONNECTING', pulse: true };

  return (
    <div style={{
      position: 'absolute', inset: 0, pointerEvents: 'none',
      fontFamily: "'Outfit', system-ui, sans-serif",
    }}>
      {/* ===== LEFT SIDEBAR ===== */}
      <div style={{
        position: 'absolute', top: 16, left: 16, bottom: 16, width: 392,
        display: 'flex', flexDirection: 'column', gap: 12, pointerEvents: 'auto', color: C.text,
      }}>
        {/* Header */}
        <div style={{ ...panelStyle, padding: 18 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <div>
              <div style={{ fontSize: 19, fontWeight: 800, letterSpacing: -0.3 }}>
                🚦 <span style={{ color: C.blue }}>Tinkune–Tripureshwor</span> Corridor
              </div>
              <div style={{ fontSize: 10, color: C.faint, letterSpacing: 1.5, marginTop: 4 }}>
                {(stats.agent || 'QUEUE-ACTUATED ADAPTIVE SIGNAL CONTROL').toUpperCase()}
              </div>
            </div>
            <div style={{
              display: 'flex', alignItems: 'center', gap: 6, fontSize: 10,
              fontWeight: 700, letterSpacing: 1, color: conn.color,
            }}>
              <StatusDot color={conn.color} pulse={conn.pulse} />
              {conn.label}
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 14 }}>
            <span style={{ fontSize: 22, fontWeight: 800, fontFamily: mono }}>{data?.time || '00:00'}</span>
            <span style={{ fontSize: 11, color: C.dim }}>step {data?.step ?? 0} · {Math.round(progress)}%</span>
          </div>
          <div style={{ height: 4, borderRadius: 4, background: 'rgba(255,255,255,0.08)', marginTop: 8, overflow: 'hidden' }}>
            <div style={{ width: `${progress}%`, height: '100%', background: `linear-gradient(90deg, ${C.blue}, ${C.cyan})`, transition: 'width 0.4s ease' }} />
          </div>
        </div>

        {status === 'offline' && (
          <div style={{ ...panelStyle, padding: 14, border: `1px solid ${C.red}55`, background: `${C.red}18` }}>
            <div style={{ fontSize: 12, fontWeight: 700, color: C.red, marginBottom: 4 }}>Simulation backend unreachable</div>
            <div style={{ fontSize: 11, color: C.dim, lineHeight: 1.5 }}>
              Start it with <code style={{ fontFamily: mono, color: C.text }}>python3 scripts/demo_web.py</code>; this view reconnects automatically.
            </div>
          </div>
        )}

        {/* KPI grid */}
        <div style={{ ...panelStyle, padding: 14 }}>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 10 }}>
            <Stat label="Vehicles" value={stats.total_vehicles ?? 0} accent="#fff" />
            <Stat label="Avg Delay" value={avgDelay} unit="s" accent={avgDelay > 120 ? C.red : avgDelay > 45 ? C.amber : C.green} />
            <Stat label="Halted" value={stats.halted ?? 0} accent={stats.halted > 60 ? C.amber : C.text} />
            <Stat label="Speed" value={speedKmh} unit="km/h" accent={C.cyan} />
            <Stat label="Arrived" value={stats.arrived ?? 0} hint="cumulative" />
            <Stat label="Injected" value={stats.injected ?? 0} accent={stats.injected > 0 ? C.cyan : C.text} hint="live added" />
          </div>
        </div>

        {/* Signal override */}
        <div style={{ ...panelStyle, padding: 16 }}>
          <div style={{
            display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, fontWeight: 700,
            color: globalDisabled ? C.amber : C.green,
          }}>
            <StatusDot color={globalDisabled ? C.amber : C.green} pulse={!globalDisabled} />
            {globalDisabled ? 'Fixed-Time Override — adaptive control paused' : 'Adaptive Control Active'}
          </div>
          <div style={{ fontSize: 10, color: C.faint, margin: '8px 0 12px' }}>
            Green goes to the longest queue; holds while vehicles remain, bounded by min/max-green.
          </div>
          <button
            onClick={toggleGlobal}
            style={{
              width: '100%', background: globalDisabled ? C.green : 'transparent',
              color: globalDisabled ? '#04130d' : C.amber,
              border: `1px solid ${globalDisabled ? C.green : C.amber}`,
              padding: '10px 14px', borderRadius: 12, fontSize: 12, fontWeight: 800,
              letterSpacing: 0.5, cursor: 'pointer', transition: 'all 0.15s',
            }}
          >
            {globalDisabled ? '✅  RESUME ADAPTIVE CONTROL' : '⏸  SWITCH TO FIXED-TIME'}
          </button>
        </div>

        {Object.keys(activeStalls).length > 0 && (
          <div style={{ ...panelStyle, padding: 14, border: `1px solid ${C.amber}55`, background: `${C.amber}14` }}>
            <div style={{ fontSize: 12, fontWeight: 700, color: C.amber, marginBottom: 6 }}>⚠️ Gridlock detected</div>
            <div style={{ fontSize: 11, color: C.dim, lineHeight: 1.5 }}>
              Queue not clearing at <b>{Object.keys(activeStalls).length}</b> junction(s) despite green — demand exceeds capacity.
            </div>
          </div>
        )}

        {/* Corridor signals + inflow control */}
        <div style={{ ...panelStyle, padding: 14, flex: 1, minHeight: 140, display: 'flex', flexDirection: 'column' }}>
          <div style={{ fontSize: 10, letterSpacing: 1.5, textTransform: 'uppercase', color: C.faint, marginBottom: 10 }}>
            Corridor Signals · {junctions.length}
          </div>
          <div style={{ overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 8 }}>
            {junctions.length === 0 && <div style={{ fontSize: 11, color: C.faint }}>Waiting for simulation data…</div>}
            {junctions.map((j) => {
              const sig = j.signal || 'red';
              const accent = signalColor(sig);
              return (
                <div key={j.key} style={{
                  display: 'flex', gap: 10, padding: '8px', borderRadius: 10,
                  background: j.is_stall ? `${C.red}18` : 'rgba(255,255,255,0.02)',
                  border: `1px solid ${j.is_stall ? C.red + '44' : C.border}`,
                }}>
                  <LampStack signal={sig} />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', gap: 6 }}>
                      <span style={{ fontSize: 12.5, fontWeight: 700, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {j.name || `Junction ${j.idx + 1}`}
                      </span>
                      <span style={{ fontSize: 10, fontWeight: 700, color: accent, fontFamily: mono, flexShrink: 0 }}>
                        {sig === 'green' ? 'GO' : sig === 'yellow' ? 'WAIT' : 'STOP'}
                        {j.time_to_switch > 0 ? ` ${j.time_to_switch}s` : ''}
                      </span>
                    </div>
                    <div style={{ fontSize: 10, color: C.faint, fontFamily: mono, marginTop: 2 }}>
                      q {j.queue ?? 0} · {Math.round(j.wait ?? 0)}s
                      {j.is_stall && <span style={{ color: C.red }}> · STALL</span>}
                      {j.recovering && <span style={{ color: C.amber }}> · RECOVERING</span>}
                    </div>
                    {j.switch_reason && (
                      <div style={{ fontSize: 9.5, color: C.dim, marginTop: 2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {j.switch_reason}
                      </div>
                    )}
                    {Array.isArray(j.phase_groups) && j.phase_groups.length > 0 && (
                      <div style={{ display: 'flex', gap: 4, marginTop: 5, flexWrap: 'wrap' }}>
                        {j.phase_groups.map((g) => (
                          <span key={g.phase} style={{
                            fontSize: 9, fontFamily: mono, padding: '1px 5px', borderRadius: 5,
                            color: g.state === 'green' ? '#04130d' : g.state === 'yellow' ? '#1a1400' : C.dim,
                            background: g.state === 'green' ? LAMP.green : g.state === 'yellow' ? LAMP.amber : 'rgba(255,255,255,0.05)',
                            border: `1px solid ${C.border}`,
                          }}>
                            {g.axis} {g.queue}
                          </span>
                        ))}
                      </div>
                    )}
                    <InflowSlider idx={j.idx} initial={inflow[String(j.idx)]} apiBase={apiBase} />
                  </div>
                  <div style={{ alignSelf: 'center' }}>
                    <Sparkline values={j.q_hist} color={j.is_stall ? C.red : accent} />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* ===== BOTTOM-RIGHT LEGEND ===== */}
      <div style={{
        position: 'absolute', right: 16, bottom: 16, ...panelStyle, padding: '12px 14px',
        fontSize: 10, color: C.dim, pointerEvents: 'none', display: 'flex', flexDirection: 'column', gap: 6,
      }}>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', maxWidth: 260 }}>
          <Legend color="#5ad19a" text="motorcycle" />
          <Legend color="#e5544b" text="car" />
          <Legend color="#4f8bf2" text="microbus" />
          <Legend color="#f59a3c" text="bus" />
          <Legend color="#b06be6" text="tempo" />
        </div>
        <div style={{ display: 'flex', gap: 12 }}>
          <Legend color={LAMP.green} text="corridor green" />
          <Legend color={LAMP.red} text="corridor red" />
        </div>
        <div style={{ color: C.faint }}>dim vehicle = stopped/slow</div>
        <div style={{ color: C.faint, marginTop: 2 }}>
          drag a junction&apos;s INFLOW slider to add traffic · drag to orbit · scroll to zoom
        </div>
      </div>
    </div>
  );
}

function Legend({ color, text }) {
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
      <span style={{ width: 8, height: 8, borderRadius: 2, background: color, boxShadow: `0 0 6px ${color}` }} />
      {text}
    </span>
  );
}
