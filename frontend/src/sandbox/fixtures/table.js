// Loomform procedural model: table (backend template/1)
// Edit freely. Keep it a single `build(THREE)` function; the checker only allows plain THREE classes and short loops.
export function build(THREE) {
  const root = new THREE.Group();
  root.name = "table";
  // pass: materials
  const primary = new THREE.MeshStandardMaterial({ color: 0x9b6b3a, roughness: 0.75, metalness: 0.0 });
  const secondary = new THREE.MeshStandardMaterial({ color: 0x6e4a24, roughness: 0.8, metalness: 0.0 });
  const accent = new THREE.MeshStandardMaterial({ color: 0x4a4d52, roughness: 0.45, metalness: 0.6 });
  // pass: blockout
  const slab = new THREE.Mesh(new THREE.BoxGeometry(1, 0.064, 0.8), primary);
  slab.position.y = 0.768;
  root.add(slab);
  // pass: details
  for (let i = 0; i < 4; i++) {
    const leg = new THREE.Mesh(new THREE.BoxGeometry(0.08, 0.736, 0.08), secondary);
    leg.position.set((0.43) * (i % 2 === 0 ? 1 : -1), 0.368, (0.33) * (i < 2 ? 1 : -1));
    root.add(leg);
  }
  const rail = new THREE.Mesh(new THREE.BoxGeometry(0.84, 0.04, 0.04), secondary);
  rail.position.set(0, 0.64, 0.33);
  root.add(rail);
  return root;
}
