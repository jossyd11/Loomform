// Loomform procedural model: mug (backend template/1)
// Edit freely. Keep it a single `build(THREE)` function; the checker only allows plain THREE classes and short loops.
export function build(THREE) {
  const root = new THREE.Group();
  root.name = "mug";
  // pass: materials
  const primary = new THREE.MeshStandardMaterial({ color: 0x2f5fb3, roughness: 0.75, metalness: 0.0 });
  const secondary = new THREE.MeshStandardMaterial({ color: 0xb7b2a4, roughness: 0.8, metalness: 0.0 });
  const accent = new THREE.MeshStandardMaterial({ color: 0x7d786c, roughness: 0.45, metalness: 0.6 });
  // pass: blockout
  const body = new THREE.Mesh(new THREE.LatheGeometry([new THREE.Vector2(0.001, 0), new THREE.Vector2(0.45, 0), new THREE.Vector2(0.5, 0.04), new THREE.Vector2(0.5, 1), new THREE.Vector2(0.45, 1), new THREE.Vector2(0.43, 0.94), new THREE.Vector2(0.43, 0.1), new THREE.Vector2(0.001, 0.1)], 32), primary);
  root.add(body);
  // pass: details
  const handle = new THREE.Mesh(new THREE.TorusGeometry(0.28, 0.05, 10, 24, 3.142), primary);
  handle.position.set(0.5, 0.52, 0);
  handle.rotation.z = -1.571;
  root.add(handle);
  return root;
}
