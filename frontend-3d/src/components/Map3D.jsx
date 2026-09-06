import { useRef, useMemo } from 'react';
import * as THREE from 'three';
import * as BufferGeometryUtils from 'three/addons/utils/BufferGeometryUtils.js';
import { useFrame } from '@react-three/fiber';
import { Html } from '@react-three/drei';
import { makeProjection } from '../geo';
import { LAMP, signalColor } from '../theme';

const DEG = Math.PI / 180;
const MAX_PER_TYPE = 3500;
const MAX_HEADLIGHTS = 7000;

/* ---------- vehicle shapes (metres, length along local -Z = forward) ---------- */
// parts: [width, height, depth, offsetX, offsetY, offsetZ]
const VEHICLE_SPECS = {
  motorcycle: { color: '#5ad19a', parts: [[0.9, 0.9, 2.2, 0, 0.55, 0]] },
  car: {
    color: '#e5544b',
    parts: [
      [3.3, 1.1, 6.6, 0, 0.55, 0],      // body
      [2.7, 1.0, 3.3, 0, 1.45, -0.3],   // cabin
    ],
  },
  tempo: {
    color: '#b06be6',
    parts: [
      [2.4, 1.5, 4.4, 0, 0.85, 0],
      [2.2, 1.2, 2.2, 0, 1.9, -0.2],
    ],
  },
  microbus: { color: '#4f8bf2', parts: [[3.3, 2.3, 8.2, 0, 1.15, 0]] },
  bus: { color: '#f59a3c', parts: [[3.5, 3.1, 13.5, 0, 1.55, 0]] },
};
const TYPE_LIST = Object.keys(VEHICLE_SPECS);
const DEFAULT_TYPE = 'car';

function makeTypeGeometry(parts) {
  const geos = parts.map(([w, h, d, ox, oy, oz]) => {
    const g = new THREE.BoxGeometry(w, h, d);
    g.translate(ox, oy, oz);
    return g;
  });
  const merged = geos.length === 1 ? geos[0] : BufferGeometryUtils.mergeGeometries(geos);
  if (geos.length > 1) geos.forEach((g) => g.dispose());
  return merged;
}

/* ---------- real vehicles: one instanced mesh per type + a headlight field ---------- */
function Vehicles({ vehicles, vIds, proj }) {
  const meshRefs = useRef({});
  const headRef = useRef();

  const geoms = useMemo(() => {
    const out = {};
    for (const t of TYPE_LIST) out[t] = makeTypeGeometry(VEHICLE_SPECS[t].parts);
    return out;
  }, []);
  const baseColors = useMemo(() => {
    const out = {};
    for (const t of TYPE_LIST) out[t] = new THREE.Color(VEHICLE_SPECS[t].color);
    return out;
  }, []);

  const byType = useMemo(() => {
    const g = {};
    for (const t of TYPE_LIST) g[t] = [];
    for (const id of vIds) {
      const v = vehicles[id];
      const t = (Array.isArray(v) && VEHICLE_SPECS[v[6]] ? v[6] : DEFAULT_TYPE);
      g[t].push(id);
    }
    return g;
  }, [vIds, vehicles]);

  const dummy = useMemo(() => new THREE.Object3D(), []);
  const tmpCol = useMemo(() => new THREE.Color(), []);
  const hlPos = useMemo(() => new THREE.Vector3(), []);

  useFrame(() => {
    if (!proj) return;
    let h = 0;
    const head = headRef.current;

    for (const t of TYPE_LIST) {
      const mesh = meshRefs.current[t];
      if (!mesh) continue;
      const ids = byType[t];
      const n = Math.min(ids.length, MAX_PER_TYPE);
      const base = baseColors[t];

      for (let i = 0; i < n; i++) {
        const v = vehicles[ids[i]];
        if (!Array.isArray(v) || v.length < 6) continue;
        const p = proj.to3D(v[0], v[1]);
        const speed = v[4] || 0;
        dummy.position.set(p[0], 0.15, p[2]);
        dummy.rotation.set(0, -v[5] * DEG, 0);
        dummy.scale.setScalar(1);
        dummy.updateMatrix();
        mesh.setMatrixAt(i, dummy.matrix);

        const lit = speed < 0.6 ? 0.5 : speed < 5 ? 0.78 : 1;
        mesh.setColorAt(i, tmpCol.copy(base).multiplyScalar(lit));

        if (head && speed > 0.8 && h < MAX_HEADLIGHTS) {
          hlPos.set(0, 0.5, -3.4).applyMatrix4(dummy.matrix);
          dummy.position.copy(hlPos);
          dummy.updateMatrix();
          head.setMatrixAt(h++, dummy.matrix);
        }
      }
      mesh.count = n;
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    }

    if (head) {
      head.count = h;
      head.instanceMatrix.needsUpdate = true;
    }
  });

  return (
    <group>
      {TYPE_LIST.map((t) => (
        <instancedMesh
          key={t}
          ref={(el) => (meshRefs.current[t] = el)}
          args={[undefined, undefined, MAX_PER_TYPE]}
          count={0}
          frustumCulled={false}
          castShadow
        >
          <primitive object={geoms[t]} attach="geometry" />
          <meshStandardMaterial
            metalness={0.45}
            roughness={0.45}
            emissive={VEHICLE_SPECS[t].color}
            emissiveIntensity={0.14}
            toneMapped={false}
          />
        </instancedMesh>
      ))}

      {/* headlight glow — one shared field of small warm emissive boxes */}
      <instancedMesh ref={headRef} args={[undefined, undefined, MAX_HEADLIGHTS]} count={0} frustumCulled={false}>
        <boxGeometry args={[2.1, 0.4, 0.5]} />
        <meshBasicMaterial color="#fff4d6" toneMapped={false} />
      </instancedMesh>
    </group>
  );
}

/* ---------- traffic-signal head ---------- */
function SignalHead({ position, name, signal, tts }) {
  const lit = signal || 'red';
  const glow = signalColor(lit);
  const lamp = (which, y) => {
    const on = lit === which || (which === 'amber' && lit === 'yellow');
    const col = on ? LAMP[which === 'amber' ? 'amber' : which] : LAMP.off;
    return (
      <mesh position={[0, y, 0]} key={which}>
        <sphereGeometry args={[2.6, 18, 18]} />
        <meshBasicMaterial color={col} toneMapped={false} />
        {on && <pointLight color={col} intensity={2.2} distance={120} />}
      </mesh>
    );
  };

  return (
    <group position={position}>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.4, 0]}>
        <ringGeometry args={[7, 11, 40]} />
        <meshBasicMaterial color={glow} transparent opacity={0.45} side={THREE.DoubleSide} />
      </mesh>
      <mesh position={[0, 12, 0]}>
        <cylinderGeometry args={[0.7, 0.7, 24]} />
        <meshStandardMaterial color="#1b2130" />
      </mesh>
      <mesh position={[0, 27, 0]}>
        <boxGeometry args={[4.4, 13, 3.4]} />
        <meshStandardMaterial color="#0c1017" />
      </mesh>
      {lamp('red', 31)}
      {lamp('amber', 27)}
      {lamp('green', 23)}

      <Html position={[0, 39, 0]} center pointerEvents="none" zIndexRange={[10, 0]}>
        <div style={{
          fontFamily: "'Outfit', system-ui, sans-serif", whiteSpace: 'nowrap',
          transform: 'translateY(-50%)', textAlign: 'center', userSelect: 'none',
        }}>
          <div style={{ fontSize: 12, fontWeight: 700, color: '#e6ebf5', textShadow: '0 1px 4px #000' }}>{name}</div>
          <div style={{ fontSize: 10, color: glow, fontWeight: 700, textShadow: '0 1px 4px #000' }}>
            {lit === 'green' ? '● GO' : lit === 'yellow' ? '● WAIT' : '● STOP'}
            {tts > 0 ? `  ${tts}s` : ''}
          </div>
        </div>
      </Html>
    </group>
  );
}

/* One post per approach — the signal head faces oncoming traffic. */
function ApproachSignal({ position, bearing, state }) {
  const s = state === 'yellow' ? 'amber' : state || 'red';
  const dot = (which, y) => {
    const on = s === which;
    const col = on ? LAMP[which] : LAMP.off;
    return (
      <mesh key={which} position={[0, y, 0.9]}>
        <sphereGeometry args={[0.62, 12, 12]} />
        <meshBasicMaterial color={col} toneMapped={false} />
        {on && <pointLight color={col} intensity={1.3} distance={44} />}
      </mesh>
    );
  };
  return (
    <group position={position} rotation={[0, -bearing * DEG, 0]}>
      <mesh position={[0, 5.5, 0]}>
        <cylinderGeometry args={[0.4, 0.4, 11]} />
        <meshStandardMaterial color="#161b28" />
      </mesh>
      <mesh position={[0, 11.6, 0.35]}>
        <boxGeometry args={[1.7, 4.8, 1.3]} />
        <meshStandardMaterial color="#0b0f17" />
      </mesh>
      {dot('red', 12.9)}
      {dot('amber', 11.6)}
      {dot('green', 10.3)}
    </group>
  );
}

export default function Map3D({ data, scene }) {
  const bounds = scene?.corridor_bounds || data?.corridor_bounds || null;
  const proj = useMemo(() => makeProjection(bounds), [bounds]);

  const roads = useMemo(() => scene?.roads || [], [scene]);
  const tlsPoints = scene?.tls_points || data?.tls_points || {};
  const locations = data?.locations || {};
  const vehicles = useMemo(() => data?.vehicles || {}, [data]);
  const getLoc = (idx) => locations[idx] ?? locations[String(idx)];

  const roadGeo = useMemo(() => {
    if (!proj || !roads.length) return null;
    const pos = [];
    for (const seg of roads) {
      if (!Array.isArray(seg) || seg.length < 2) continue;
      for (let i = 0; i < seg.length - 1; i++) {
        const a = proj.to3D(seg[i][0], seg[i][1]);
        const b = proj.to3D(seg[i + 1][0], seg[i + 1][1]);
        pos.push(a[0], 0.2, a[2], b[0], 0.2, b[2]);
      }
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    return g;
  }, [roads, proj]);

  const vIds = useMemo(
    () => Object.keys(vehicles).filter((id) => !id.startsWith('_')),
    [vehicles],
  );

  if (!proj) return null;

  return (
    <group>
      {/* ground */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -2, 0]} receiveShadow>
        <planeGeometry args={[16000, 16000]} />
        <meshStandardMaterial color="#0a0d15" roughness={0.95} metalness={0.05} />
      </mesh>

      {/* road network (corridor box only) — one merged draw call */}
      {roadGeo && (
        <lineSegments geometry={roadGeo}>
          <lineBasicMaterial color="#2c4b80" transparent opacity={0.6} />
        </lineSegments>
      )}

      {/* signal heads — central marker + one post per approach direction */}
      {Object.values(tlsPoints).map((p, i) => {
        const [x, , z] = proj.to3D(p.lon, p.lat);
        const loc = getLoc(p.id);
        const states = loc?.approach_states || [];
        return (
          <group key={`tls-${p.id ?? i}`}>
            <SignalHead
              position={[x, 0, z]}
              name={p.name || loc?.name || `Junction ${(p.id ?? i) + 1}`}
              signal={loc?.signal}
              tts={loc?.time_to_switch ?? 0}
            />
            {(p.approaches || []).map((a, ai) => {
              const [ax, , az] = proj.to3D(a.lon, a.lat);
              return (
                <ApproachSignal
                  key={ai}
                  position={[ax, 0, az]}
                  bearing={a.bearing ?? 0}
                  state={states[ai] || 'red'}
                />
              );
            })}
          </group>
        );
      })}

      {/* live SUMO vehicles, shaped + coloured by type */}
      {vIds.length > 0 && <Vehicles vehicles={vehicles} vIds={vIds} proj={proj} />}
    </group>
  );
}
