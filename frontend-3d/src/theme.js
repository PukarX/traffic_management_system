// Shared design tokens for the HUD overlay.
export const C = {
  panel: 'rgba(11, 14, 22, 0.72)',
  panelSolid: '#0b0e16',
  border: 'rgba(255, 255, 255, 0.08)',
  borderStrong: 'rgba(255, 255, 255, 0.16)',
  text: '#e6ebf5',
  dim: '#8b98b0',
  faint: '#5c6880',
  green: '#22e0a1',
  red: '#ff4d6d',
  amber: '#ffb545',
  blue: '#4facfe',
  cyan: '#00f2fe',
  violet: '#a78bfa',
};

// Traffic-signal lamp colours (lit vs dark).
export const LAMP = {
  red: '#ff3b52',
  amber: '#ffc046',
  green: '#27e39b',
  off: '#232a3a',
};

// Map a backend `signal` value to its lit lamp colour.
export const signalColor = (s) =>
  s === 'green' ? LAMP.green : s === 'yellow' ? LAMP.amber : LAMP.red;

export const panelStyle = {
  background: C.panel,
  backdropFilter: 'blur(18px)',
  WebkitBackdropFilter: 'blur(18px)',
  border: `1px solid ${C.border}`,
  borderRadius: 16,
  boxShadow: '0 20px 50px rgba(0, 0, 0, 0.45)',
};

export const mono =
  "'SF Mono', 'JetBrains Mono', ui-monospace, Menlo, Consolas, monospace";
