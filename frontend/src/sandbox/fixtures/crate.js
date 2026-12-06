// Loomform procedural model: crate (backend template/1)
// Edit freely. Keep it a single `build(THREE)` function; the checker only allows plain THREE classes and short loops.
export function build(THREE) {
  const root = new THREE.Group();
  root.name = "crate";
  // pass: materials
  const primary = new THREE.MeshStandardMaterial({ color: 0xa0723c, roughness: 0.75, metalness: 0.0 });
  const secondary = new THREE.MeshStandardMaterial({ color: 0x6e4a24, roughness: 0.8, metalness: 0.0 });
  const accent = new THREE.MeshStandardMaterial({ color: 0x4a4d52, roughness: 0.45, metalness: 0.6 });
  // pass: blockout
  const body = new THREE.Mesh(new THREE.BoxGeometry(1, 0.8, 0.8), primary);
  body.position.y = 0.4;
  root.add(body);
  // pass: details
  for (let i = 0; i < 4; i++) {
    const post = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.816, 0.08), secondary);
    post.position.set((0.5) * (i % 2 === 0 ? 1 : -1), 0.4, (0.4) * (i < 2 ? 1 : -1));
    root.add(post);
  }
  for (let i = 0; i < 3; i++) {
    const slat = new THREE.Mesh(new THREE.BoxGeometry(1.01, 0.056, 0.808), secondary);
    slat.position.y = 0.16 + i * 0.24;
    root.add(slat);
  }
  const label = new THREE.Mesh(new THREE.BoxGeometry(0.3, 0.144, 0.01), accent);
  label.position.set(0, 0.44, 0.406);
  root.add(label);
  return root;
}
