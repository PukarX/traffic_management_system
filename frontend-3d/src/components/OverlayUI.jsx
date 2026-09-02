import React from 'react';

export default function OverlayUI({ data }) {
  const stats = data.stats || {};
  const disabledList = data.disabled_tls || [];
  const globalDisabled = disabledList.includes('ALL');
  const activeStalls = data.active_stalls || {};

  const toggleGlobalAI = async () => {
    const state = globalDisabled ? 'ai' : 'manual';
    fetch(`http://localhost:8888/api/override?tls_id=ALL&state=${state}`).catch(console.error);
  };

  return (
    <div style={{ position: 'absolute', top: 0, left: 0, width: '100%', height: '100%', pointerEvents: 'none', display: 'flex' }}>
      
      {/* Sidebar - Glassmorphism HUD */}
      <div style={{ 
        width: '450px', 
        background: 'linear-gradient(180deg, rgba(13,16,30,0.85) 0%, rgba(9,9,14,0.95) 100%)', 
        backdropFilter: 'blur(20px)', 
        WebkitBackdropFilter: 'blur(20px)',
        borderRight: '1px solid rgba(255,255,255,0.05)', 
        padding: '24px', 
        display: 'flex', 
        flexDirection: 'column', 
        gap: '24px', 
        pointerEvents: 'auto',
        color: '#e2e8f0',
        boxShadow: '10px 0 30px rgba(0,0,0,0.5)'
      }}>
        
        {/* Header */}
        <div>
          <h1 style={{ fontSize: '28px', fontWeight: '800', margin: 0, letterSpacing: '-0.5px' }}>
            🚦 <span style={{color: '#4facfe'}}>Kathmandu</span> 3D
          </h1>
          <p style={{ fontSize: '11px', color: '#94a3b8', marginTop: '6px', letterSpacing: '1px' }}>AI SIGNAL CONTROL · DIGITAL TWIN</p>
        </div>
        
        {/* Controls */}
        <div style={{ display: 'flex', gap: '12px', alignItems: 'center' }}>
          <div style={{ 
            background: globalDisabled ? 'rgba(239, 68, 68, 0.2)' : 'rgba(34, 197, 94, 0.2)', 
            color: globalDisabled ? '#ef4444' : '#22c55e', 
            border: `1px solid ${globalDisabled ? 'rgba(239, 68, 68, 0.4)' : 'rgba(34, 197, 94, 0.4)'}`,
            padding: '8px 16px', 
            borderRadius: '20px', 
            fontSize: '13px', 
            fontWeight: 'bold',
            boxShadow: globalDisabled ? '0 0 15px rgba(239,68,68,0.2)' : '0 0 15px rgba(34,197,94,0.2)'
          }}>
            {globalDisabled ? 'AI Overridden' : 'AI Active'}
          </div>
          <button 
            onClick={toggleGlobalAI}
            style={{ 
              background: globalDisabled ? '#22c55e' : '#ef4444', 
              color: 'white', 
              border: 'none', 
              padding: '9px 18px', 
              borderRadius: '20px', 
              fontSize: '13px', 
              fontWeight: 'bold', 
              cursor: 'pointer',
              transition: 'all 0.2s',
              boxShadow: '0 4px 10px rgba(0,0,0,0.3)'
            }}
          >
            {globalDisabled ? '✅ Resume AI Control' : '🚨 Trigger Safety Override'}
          </button>
        </div>

        {/* KPIs */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px' }}>
          <div style={{ background: 'rgba(255,255,255,0.03)', padding: '20px', borderRadius: '16px', border: '1px solid rgba(255,255,255,0.05)' }}>
            <div style={{ fontSize: '11px', color: '#94a3b8', textTransform: 'uppercase', marginBottom: '8px', letterSpacing: '0.5px' }}>Vehicles on Road</div>
            <div style={{ fontSize: '32px', fontWeight: '800', color: '#fff' }}>{stats.total_vehicles || 0}</div>
          </div>
          <div style={{ background: 'rgba(255,255,255,0.03)', padding: '20px', borderRadius: '16px', border: '1px solid rgba(255,255,255,0.05)' }}>
            <div style={{ fontSize: '11px', color: '#94a3b8', textTransform: 'uppercase', marginBottom: '8px', letterSpacing: '0.5px' }}>Avg Delay (s)</div>
            <div style={{ fontSize: '32px', fontWeight: '800', color: '#fff' }}>{stats.avg_delay || 0}</div>
          </div>
        </div>
        
        {/* Active Stalls Warning */}
        {Object.keys(activeStalls).length > 0 && (
          <div style={{ background: 'rgba(245, 158, 11, 0.1)', border: '1px solid rgba(245, 158, 11, 0.3)', padding: '16px', borderRadius: '12px' }}>
            <h3 style={{ color: '#f59e0b', fontSize: '13px', margin: '0 0 8px 0', display: 'flex', alignItems: 'center', gap: '8px' }}>
              ⚠️ Auto-Recovery Active
            </h3>
            <p style={{ fontSize: '12px', color: '#cbd5e1', margin: 0, lineHeight: 1.5 }}>
              The system detected severe gridlock at <b>{Object.keys(activeStalls).length} junction(s)</b>. The AI has been temporarily paused to allow the fallback standard program to flush the traffic.
            </p>
          </div>
        )}

      </div>
    </div>
  );
}
