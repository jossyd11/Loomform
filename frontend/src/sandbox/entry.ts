// Runs inside the sandboxed iframe (sandbox="allow-scripts", no same-origin, no network by CSP).
// It receives code from the page that embedded it, builds the model, shows it turning, and
// reports numbers back. It never fetches anything.
import * as THREE from "three";
import { check, type RunResult } from "./core";

const parentWindow = window.parent;
const canvas = document.getElementById("c") as HTMLCanvasElement;
let renderer: THREE.WebGLRenderer | null = null;
try {
  renderer = new THREE.WebGLRenderer({ canvas, antialias: true, preserveDrawingBuffer: true });
} catch {
  document.body.insertAdjacentHTML("beforeend", '<p style="position:absolute;inset:0;margin:0;display:grid;place-items:center;color:#8c97a8;font:14px system-ui">3D preview is not available in this browser (WebGL is off). The checks still ran.</p>');
}
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x0e1117);
const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 2000);
scene.add(new THREE.HemisphereLight(0xffffff, 0x445566, 1.6));
const sun = new THREE.DirectionalLight(0xffffff, 2.2);
sun.position.set(3, 5, 2);
scene.add(sun);
scene.add(new THREE.GridHelper(4, 16, 0x556070, 0x2a3140));
let model: THREE.Object3D | null = null;
let radius = 1;

function resize() {
  const w = window.innerWidth || 1, h = window.innerHeight || 1;
  renderer?.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
}
window.addEventListener("resize", resize);
resize();

function frame(t: number) {
  if (model) model.rotation.y = t / 4000;
  renderer?.render(scene, camera);
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

function post(msg: unknown) {
  parentWindow.postMessage(msg, "*"); // this frame has no origin of its own; the page checks event.source
}

window.addEventListener("message", (ev: MessageEvent) => {
  if (ev.source !== parentWindow) return;
  const data = ev.data as { type?: string; code?: unknown };
  if (data?.type === "run" && typeof data.code === "string") {
    if (model) { scene.remove(model); model = null; }
    const res: RunResult & { root?: THREE.Object3D } = check(THREE, data.code);
    if (res.root) {
      model = res.root;
      const box = new THREE.Box3().setFromObject(model);
      const c = box.getCenter(new THREE.Vector3());
      const s = box.getSize(new THREE.Vector3());
      radius = Math.max(s.x, s.y, s.z) || 1;
      model.position.sub(new THREE.Vector3(c.x, box.min.y, c.z)); // stand it on the grid
      const outer = new THREE.Group();
      outer.add(model);
      scene.add(outer);
      model = outer;
      camera.position.set(radius * 1.4, radius * 1.1, radius * 1.8);
      camera.lookAt(0, s.y / 2, 0);
    }
    post({ type: "result", ok: res.ok, metrics: res.metrics, problems: res.problems, error: res.error });
  } else if (data?.type === "snapshot") {
    post({ type: "snapshot", png: canvas.toDataURL("image/png") });
  }
});
post({ type: "ready" });
