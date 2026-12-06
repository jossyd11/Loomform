// Loomform procedural model: barrel (backend template/1)
// Edit freely. Keep it a single `build(THREE)` function; the checker only allows plain THREE classes and short loops.
export function build(THREE) {
  const root = new THREE.Group();
  root.name = "barrel";
  // pass: materials
  const primary = new THREE.MeshStandardMaterial({ color: 0x8a5a2b, roughness: 0.75, metalness: 0.0 });
  const secondary = new THREE.MeshStandardMaterial({ color: 0x5d3a1a, roughness: 0.8, metalness: 0.0 });
  const accent = new THREE.MeshStandardMaterial({ color: 0x3d4147, roughness: 0.45, metalness: 0.6 });
  // pass: blockout
  const body = new THREE.Mesh(new THREE.LatheGeometry([new THREE.Vector2(0.4, 0), new THREE.Vector2(0.485, 0.195), new THREE.Vector2(0.5, 0.65), new THREE.Vector2(0.485, 1.105), new THREE.Vector2(0.4, 1.3)], 32), primary);
  root.add(body);
  // pass: details
  for (let i = 0; i < 3; i++) {
    const hoop = new THREE.Mesh(new THREE.TorusGeometry(0.495, 0.018, 8, 40), accent);
    hoop.rotation.x = 1.571;
    hoop.position.y = 0.26 + i * 0.39;
    root.add(hoop);
  }
  return root;
}
