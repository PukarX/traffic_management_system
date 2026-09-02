import React, { useRef, useMemo } from 'react';
import * as THREE from 'three';
import { useFrame } from '@react-three/fiber';
import { Line } from '@react-three/drei';

const SCALE = 30000;
const CENTER_LON = 85.3300;
const CENTER_LAT = 27.7055;

const to3D = (lon, lat) => {
  return [(lon - CENTER_LON) * SCALE, 0, -(lat - CENTER_LAT) * SCALE];
};

export default function Map3D({ data }) {
  const meshRef = useRef();
  
  const vehicles = data?.vehicles || {};
  const vIds = Object.keys(vehicles);
  const count = vIds.length;
  
  const roads = data?.roads || [];
  const tlsPoints = data?.tls_points || {};
  const locations = data?.locations || [];

  const dummy = useMemo(() => new THREE.Object3D(), []);
  
  // Neon Sci-Fi Colors
  const colorGreen = useMemo(() => new THREE.Color('#00f2fe'), []);
  const colorRed = useMemo(() => new THREE.Color('#ff003c'), []);
  const colorOrange = useMemo(() => new THREE.Color('#ffb700'), []);

  useFrame(() => {
    if (!meshRef.current) return;
    vIds.forEach((id, i) => {
      const v = vehicles[id];
      const [lon, lat, colStr, rad, speed, angle] = v;
      const [x, y, z] = to3D(lon, lat);
      
      dummy.position.set(x, 2, z); // Hover slightly above road
      dummy.rotation.y = -angle * (Math.PI / 180);
      dummy.updateMatrix();
      meshRef.current.setMatrixAt(i, dummy.matrix);
      
      let color = colorGreen;
      if (speed < 1.0) color = colorRed;
      else if (speed < 5.0) color = colorOrange;
      meshRef.current.setColorAt(i, color);
    });
    meshRef.current.instanceMatrix.needsUpdate = true;
    if (meshRef.current.instanceColor) meshRef.current.instanceColor.needsUpdate = true;
  });

  return (
    <group>
      {/* Ground Plane */}
      <mesh rotation={[-Math.PI/2, 0, 0]} position={[0, -2, 0]}>
        <planeGeometry args={[20000, 20000]} />
        <meshStandardMaterial color="#040610" roughness={0.8} />
      </mesh>
      
      {/* Road Network (Glowing Lines) */}
      {roads.map((segment, i) => {
        const points = segment.map(([lon, lat]) => {
          const [x, y, z] = to3D(lon, lat);
          return new THREE.Vector3(x, 0, z);
        });
        return (
          <Line key={i} points={points} color="#1d284f" lineWidth={2} opacity={0.6} transparent />
        );
      })}

      {/* Traffic Lights */}
      {Object.values(tlsPoints).map((point, i) => {
        const [x, y, z] = to3D(point.lon, point.lat);
        const locData = locations.find(l => l.id === point.id);
        const isGreen = locData ? locData.is_green : false;
        const color = isGreen ? '#00ffaa' : '#ff003c';
        
        return (
          <group key={i} position={[x, 0, z]}>
            <mesh position={[0, 10, 0]}>
              <cylinderGeometry args={[1, 1, 20]} />
              <meshStandardMaterial color="#222" />
            </mesh>
            <mesh position={[0, 20, 0]}>
              <sphereGeometry args={[4]} />
              <meshBasicMaterial color={color} />
            </mesh>
            <pointLight position={[0, 20, 0]} color={color} intensity={2} distance={100} />
          </group>
        );
      })}
      
      {/* Cars (Sci-Fi Glow Boxes) */}
      <instancedMesh ref={meshRef} args={[null, null, 10000]} count={count}>
        <boxGeometry args={[3, 2, 8]} />
        <meshPhysicalMaterial 
           metalness={0.8} 
           roughness={0.2} 
           clearcoat={1.0}
           emissive={"#ffffff"}
           emissiveIntensity={0.1}
        />
      </instancedMesh>
    </group>
  );
}
