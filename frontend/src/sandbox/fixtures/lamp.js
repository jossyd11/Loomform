// Loomform procedural model: lamp (backend template/1)
// Edit freely. Keep it a single `build(THREE)` function; the checker only allows plain THREE classes and short loops.
export function build(THREE) {
  const root = new THREE.Group();
  root.name = "lamp";
  // pass: materials
  const primary = new THREE.MeshStandardMaterial({ color: 0x3d4147, roughness: 0.75, metalness: 0.3 });
  const secondary = new THREE.MeshStandardMaterial({ color: 0xe6dcc3, roughness: 0.8, metalness: 0.0 });
  const accent = new THREE.MeshStandardMaterial({ color: 0xffd98a, roughness: 0.45, metalness: 0.6 });
  // pass: blockout
  const base = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.288, 0.064, 32), secondary);
  base.position.y = 0.032;
  root.add(base);
  const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.014, 0.014, 1.248, 12), primary);
  pole.position.y = 0.688;
  root.add(pole);
  // pass: details
  const shade = new THREE.Mesh(new THREE.CylinderGeometry(0.132, 0.312, 0.32, 32, 1, true), secondary);
  shade.position.y = 1.44;
  root.add(shade);
  const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.084, 24, 16), new THREE.MeshStandardMaterial({ color: 0xffd98a, emissive: 0xffd98a, emissiveIntensity: 1.2 }));
  bulb.position.y = 1.408;
  root.add(bulb);
  return root;
}
