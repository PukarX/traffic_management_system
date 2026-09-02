import React, { useState, useEffect } from 'react';
import { Canvas } from '@react-three/fiber';
import { OrbitControls, Stars, Sky } from '@react-three/drei';
import Map3D from './components/Map3D';
import OverlayUI from './components/OverlayUI';

function App() {
  const [data, setData] = useState(null);

  useEffect(() => {
    const fetchData = async () => {
      try {
        const res = await fetch('http://localhost:8888/data');
        const json = await res.json();
        setData(json);
      } catch (err) {
        console.error("Error fetching data", err);
      }
    };
    
    fetchData();
    const interval = setInterval(fetchData, 1000);
    return () => clearInterval(interval);
  }, []);

  return (
    <div style={{ width: '100vw', height: '100vh', background: '#09090e', position: 'relative', overflow: 'hidden' }}>
      
      {/* 3D Canvas Layer */}
      <Canvas camera={{ position: [0, 800, 800], fov: 45 }}>
        <color attach="background" args={['#09090e']} />
        <ambientLight intensity={0.5} />
        <directionalLight position={[100, 200, 50]} intensity={1.5} />
        <Stars radius={100} depth={50} count={5000} factor={4} saturation={0} fade speed={1} />
        
        <Map3D data={data} />
        
        <OrbitControls 
          enableDamping 
          dampingFactor={0.05} 
          minDistance={100} 
          maxDistance={3000} 
          maxPolarAngle={Math.PI / 2 - 0.05} 
        />
      </Canvas>

      {/* 2D UI Overlay */}
      {data && <OverlayUI data={data} />}
      
    </div>
  );
}

export default App;
