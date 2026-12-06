// The part of the code sandbox that has no browser-only pieces, so it can be tested. It builds a model
// from generated code and measures it. It runs INSIDE the sandboxed frame, never on the server.
import type * as ThreeNS from "three";

export type Three = typeof ThreeNS;

export interface Metrics {
  meshes: number;
  triangles: number;
  size: [number, number, number];
  center: [number, number, number];
  materials: number;
}

export const LIMITS = { meshes: 2000, triangles: 200_000, minSize: 0.01, maxSize: 1000 };

/** The generated file is `export function build(THREE) {...}`. A function body cannot `export`, so drop the keyword. */
export function stripExport(code: string): string {
  return code.replace(/^\s*export\s+function\s+build\b/m, "function build");
}

// Names the generated code should never reach. The server's checker already refuses them; hiding them
// here too is a second layer. (`eval` cannot be a parameter name in strict mode; the checker refuses it.) The real wall is the sandboxed frame (no origin, no network by CSP).
const HIDDEN = ["window", "document", "fetch", "XMLHttpRequest", "WebSocket", "Worker", "parent", "top", "globalThis", "self",
  "localStorage", "sessionStorage", "indexedDB", "navigator", "location", "Function", "importScripts", "postMessage", "process"];

export function runBuild(THREE: Three, code: string): ThreeNS.Object3D {
  const fn = new Function("THREE", ...HIDDEN, `"use strict";\n${stripExport(code)}\nreturn build(THREE);`);
  const root = fn(THREE);
  if (!root || !(root as ThreeNS.Object3D).isObject3D) throw new Error("build(THREE) must return the group it built.");
  return root as ThreeNS.Object3D;
}

export function measure(THREE: Three, root: ThreeNS.Object3D): Metrics {
  let meshes = 0, triangles = 0;
  const mats = new Set<unknown>();
  root.updateMatrixWorld(true);
  root.traverse((o) => {
    const m = o as ThreeNS.Mesh;
    if (!m.isMesh) return;
    meshes++;
    const g = m.geometry;
    const count = g.index ? g.index.count : g.attributes.position?.count ?? 0;
    triangles += Math.floor(count / 3);
    (Array.isArray(m.material) ? m.material : [m.material]).forEach((x) => mats.add(x));
  });
  const box = new THREE.Box3().setFromObject(root);
  const size = box.getSize(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());
  return { meshes, triangles, size: [size.x, size.y, size.z], center: [center.x, center.y, center.z], materials: mats.size };
}

export function problems(m: Metrics): string[] {
  const out: string[] = [];
  if (m.meshes === 0) out.push("The model has no meshes.");
  if (m.meshes > LIMITS.meshes) out.push(`The model has ${m.meshes} meshes; the limit is ${LIMITS.meshes}.`);
  if (m.triangles > LIMITS.triangles) out.push(`The model has ${m.triangles} triangles; the limit is ${LIMITS.triangles}.`);
  const dims = [...m.size, ...m.center];
  if (dims.some((v) => !Number.isFinite(v))) out.push("The model has an invalid size (NaN).");
  else if (Math.max(...m.size) < LIMITS.minSize) out.push("The model is almost invisible (tiny).");
  else if (Math.max(...m.size) > LIMITS.maxSize) out.push("The model is enormous.");
  return out;
}

export interface RunResult { ok: boolean; metrics?: Metrics; problems: string[]; error?: string }

export function check(THREE: Three, code: string): RunResult & { root?: ThreeNS.Object3D } {
  try {
    const root = runBuild(THREE, code);
    const metrics = measure(THREE, root);
    const p = problems(metrics);
    return { ok: p.length === 0, metrics, problems: p, root };
  } catch (e) {
    return { ok: false, problems: [], error: e instanceof Error ? e.message : String(e) };
  }
}
