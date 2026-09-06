import { useState, useEffect, useRef } from 'react';
import { Canvas, useThree } from '@react-three/fiber';
import { OrbitControls, Stars, Grid } from '@react-three/drei';
import Map3D from './components/Map3D';
import OverlayUI from './components/OverlayUI';
import { makeProjection } from './geo';
import { C } from './theme';

const API = 'http://localhost:8888';

/* Frames the camera on the corridor once its bounds are known. */
function CameraRig({ bounds }) {
  const camera = useThree((s) => s.camera);
  const controls = useThree((s) => s.controls);
  const done = useRef(false);

  useEffect(() => {
    if (done.current || !bounds) return;
    const proj = makeProjection(bounds);
    if (!proj) return;
    const r = Math.hypot(proj.halfW, proj.halfD);
    camera.position.set(r * 0.28, r * 1.75, r * 1.9);
    camera.near = 1;
    camera.far = r * 20;
    camera.updateProjectionMatrix();
    if (controls) {
      controls.target.set(0, 0, 0);
      controls.maxDistance = r * 4;
      controls.update();
    }
    done.current = true;
  }, [bounds, camera, controls]);

  return null;
}

export default function App() {
  const [data, setData] = useState(null);
  const [scene, setScene] = useState(null);
  const [status, setStatus] = useState('connecting'); // connecting | live | offline
  const missRef = useRef(0);

  // one-time scene fetch (roads + static markers), retried until it lands
  useEffect(() => {
    let alive = true;
    const grab = async () => {
      try {
        const res = await fetch(`${API}/scene`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const json = await res.json();
        if (alive) setScene(json);
      } catch {
        if (alive) setTimeout(grab, 2000);
      }
    };
    grab();
    return () => {
      alive = false;
    };
  }, []);

  // 1 Hz dynamic poll
  useEffect(() => {
    let alive = true;
    const tick = async () => {
      try {
        const res = await fetch(`${API}/data`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const json = await res.json();
        if (!alive) return;
        missRef.current = 0;
        setData(json);
        setStatus('live');
      } catch {
        if (!alive) return;
        missRef.current += 1;
        if (missRef.current >= 2) setStatus('offline');
      }
    };
    tick();
    const id = setInterval(tick, 1000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, []);

  const bounds = scene?.corridor_bounds || data?.corridor_bounds || null;

  return (
    <div style={{ width: '100vw', height: '100vh', background: '#05070d', position: 'relative', overflow: 'hidden' }}>
      <Canvas
        shadows
        dpr={[1, 2]}
        camera={{ position: [900, 2600, 2800], fov: 45, near: 1, far: 40000 }}
        gl={{ antialias: true }}
      >
        <color attach="background" args={['#05070d']} />
        <fog attach="fog" args={['#05070d', 2200, 9000]} />

        <ambientLight intensity={0.38} />
        <hemisphereLight args={['#2a3d66', '#05070d', 0.6]} />
        <directionalLight position={[600, 1100, 500]} intensity={1.3} castShadow shadow-mapSize={[1024, 1024]} />
        <pointLight position={[-800, 500, -600]} intensity={0.5} color={C.blue} />
        <pointLight position={[800, 450, 600]} intensity={0.45} color={C.violet} />

        <Stars radius={9000} depth={1200} count={6000} factor={26} saturation={0} fade speed={0.5} />

        <Grid
          position={[0, -1.5, 0]}
          args={[10, 10]}
          cellSize={60}
          cellThickness={0.5}
          cellColor="#152036"
          sectionSize={300}
          sectionThickness={1}
          sectionColor="#2f6fb0"
          fadeDistance={6000}
          fadeStrength={2}
          infiniteGrid
        />

        <Map3D data={data} scene={scene} />

        <OrbitControls
          makeDefault
          enableDamping
          dampingFactor={0.05}
          minDistance={150}
          maxDistance={9000}
          maxPolarAngle={Math.PI / 2 - 0.04}
          target={[0, 0, 0]}
        />
        <CameraRig bounds={bounds} />
      </Canvas>

      <OverlayUI data={data} status={status} apiBase={API} />

      {!data && (
        <div
          style={{
            position: 'absolute', inset: 0, display: 'flex', alignItems: 'center',
            justifyContent: 'center', flexDirection: 'column', gap: 12, color: C.dim,
            fontFamily: "'Outfit', system-ui, sans-serif", pointerEvents: 'none',
          }}
        >
          <div className="spin" style={{
            width: 28, height: 28, borderRadius: '50%',
            border: `3px solid ${C.border}`, borderTopColor: C.blue,
          }} />
          <div style={{ fontSize: 13 }}>
            {status === 'offline' ? 'Waiting for simulation backend…' : 'Connecting to simulation…'}
          </div>
        </div>
      )}
    </div>
  );
}
