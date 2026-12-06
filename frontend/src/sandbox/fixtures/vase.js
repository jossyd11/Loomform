// Loomform procedural model: vase (backend template/1)
// Edit freely. Keep it a single `build(THREE)` function; the checker only allows plain THREE classes and short loops.
export function build(THREE) {
  const root = new THREE.Group();
  root.name = "vase";
  // pass: materials
  const primary = new THREE.MeshStandardMaterial({ color: 0x4f7ea8, roughness: 0.75, metalness: 0.0 });
  const secondary = new THREE.MeshStandardMaterial({ color: 0x2f4f6c, roughness: 0.8, metalness: 0.0 });
  const accent = new THREE.MeshStandardMaterial({ color: 0xd8d4c8, roughness: 0.45, metalness: 0.6 });
  // pass: blockout
  const body = new THREE.Mesh(new THREE.LatheGeometry([new THREE.Vector2(0.2, 0), new THREE.Vector2(0.34, 0.225), new THREE.Vector2(0.42, 0.675), new THREE.Vector2(0.3, 1.2), new THREE.Vector2(0.2, 1.425), new THREE.Vector2(0.24, 1.5)], 40), primary);
  root.add(body);
  // pass: details
  const rim = new THREE.Mesh(new THREE.TorusGeometry(0.24, 0.012, 8, 32), accent);
  rim.rotation.x = 1.571;
  rim.position.y = 1.5;
  root.add(rim);
  return root;
}
