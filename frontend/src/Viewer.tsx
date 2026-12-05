import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { api } from "./api";

/** Shows a GLB owned by the signed-in user. The file is fetched with the session
 *  cookie, turned into a blob URL, and parsed in the browser. */
export default function Viewer({ assetId }: { assetId: string | null }) {
  const mount = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"idle" | "loading" | "ready" | "error">("idle");

  useEffect(() => {
    const el = mount.current;
    if (!el) return;
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 100);
    camera.position.set(1.6, 1.2, 1.9);
    scene.add(new THREE.HemisphereLight(0xffffff, 0x445566, 1.6));
    const sun = new THREE.DirectionalLight(0xffffff, 2.2);
    sun.position.set(3, 5, 2);
    scene.add(sun);
    scene.add(new THREE.GridHelper(4, 16, 0x556070, 0x2a3140));
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.autoRotate = true;
    controls.autoRotateSpeed = 1.2;

    const resize = () => {
      const w = el.clientWidth || 1, h = el.clientHeight || 1;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(el);
    resize();

    let raf = 0;
    const tick = () => { controls.update(); renderer.render(scene, camera); raf = requestAnimationFrame(tick); };
    tick();

    let cancelled = false;
    let model: THREE.Object3D | null = null;
    let url: string | null = null;
    if (assetId) {
      setState("loading");
      api.assetBlob(assetId)
        .then((blob) => {
          if (cancelled) return;
          url = URL.createObjectURL(blob);
          return new GLTFLoader().loadAsync(url);
        })
        .then((gltf) => {
          if (!gltf || cancelled) return;
          model = gltf.scene;
          const box = new THREE.Box3().setFromObject(model);
          const size = box.getSize(new THREE.Vector3()).length() || 1;
          model.scale.setScalar(1.6 / size);
          box.setFromObject(model);
          model.position.sub(box.getCenter(new THREE.Vector3()));
          model.position.y -= box.min.y - model.position.y; // sit on the grid
          scene.add(model);
          setState("ready");
        })
        .catch(() => !cancelled && setState("error"));
    } else {
      setState("idle");
    }

    return () => {
      cancelled = true;
      cancelAnimationFrame(raf);
      ro.disconnect();
      controls.dispose();
      model?.traverse((o) => {
        const m = o as THREE.Mesh;
        if (m.isMesh) {
          m.geometry.dispose();
          const mats = Array.isArray(m.material) ? m.material : [m.material];
          mats.forEach((mat) => {
            Object.values(mat).forEach((v) => (v as THREE.Texture)?.isTexture && (v as THREE.Texture).dispose());
            mat.dispose();
          });
        }
      });
      renderer.dispose();
      renderer.domElement.remove();
      if (url) URL.revokeObjectURL(url);
    };
  }, [assetId]);

  return (
    <div className="viewer" ref={mount} aria-label="3D viewer">
      {state !== "ready" && (
        <div className="viewer-note">
          {state === "idle" && "Pick a finished job to see its model."}
          {state === "loading" && "Loading model…"}
          {state === "error" && "The model could not be loaded."}
        </div>
      )}
    </div>
  );
}
