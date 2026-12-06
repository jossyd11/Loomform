import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { api } from "./api";

export interface ViewerProps {
  assetId: string | null;
  /** A texture drawn over the model in place of its own colours (the confidence map). */
  overlayAssetId?: string | null;
  showOverlay?: boolean;
  /** 0 = pieces in place, 1 = pieces pushed apart (for models made of separate parts). */
  explode?: number;
  /** Per-part offsets in metres for a wind-test replay, and the scale from metres to model units. */
  offsets?: Record<string, number[]> | null;
  metresPerUnit?: number;
  /** Show colliders as wireframes from this asset. */
  colliderAssetId?: string | null;
}

/** Shows a GLB owned by the signed-in user. The file is fetched with the session cookie,
 *  turned into a blob URL, and parsed in the browser. */
export default function Viewer({ assetId, overlayAssetId, showOverlay, explode = 0, offsets, metresPerUnit = 1, colliderAssetId }: ViewerProps) {
  const mount = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"idle" | "loading" | "ready" | "error" | "nogl">("idle");
  const live = useRef<{ model: THREE.Object3D | null; collider: THREE.Object3D | null; overlay: THREE.Texture | null;
    home: Map<THREE.Object3D, THREE.Vector3>; originals: Map<THREE.Mesh, THREE.Material | THREE.Material[]>; scene: THREE.Scene | null }>(
    { model: null, collider: null, overlay: null, home: new Map(), originals: new Map(), scene: null });
  const [loaded, setLoaded] = useState(0); // bumps when a model or overlay finished loading, so the effects below re-run

  useEffect(() => {
    const el = mount.current;
    if (!el) return;
    const L = live.current;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      setState("nogl");
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    L.scene = scene;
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
    controls.addEventListener("start", () => { controls.autoRotate = false; });

    const resize = () => {
      const w = el.clientWidth || 1, h = el.clientHeight || 1;
      renderer.setSize(w, h, false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(el);
    resize();

    const clock = new THREE.Clock();
    let mixer: THREE.AnimationMixer | null = null;
    let raf = 0;
    const tick = () => { mixer?.update(clock.getDelta()); controls.update(); renderer.render(scene, camera); raf = requestAnimationFrame(tick); };
    tick();

    let cancelled = false;
    let url: string | null = null;
    L.home = new Map();
    L.originals = new Map();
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
          const model = gltf.scene;
          const box = new THREE.Box3().setFromObject(model);
          const size = box.getSize(new THREE.Vector3()).length() || 1;
          model.scale.setScalar(1.6 / size);
          box.setFromObject(model);
          model.position.sub(box.getCenter(new THREE.Vector3()));
          model.position.y -= box.min.y - model.position.y; // sit on the grid
          scene.add(model);
          L.model = model;
          model.children.forEach((c) => L.home.set(c, c.position.clone()));
          model.traverse((o) => { const m = o as THREE.Mesh; if (m.isMesh) L.originals.set(m, m.material); });
          if (gltf.animations.length) {
            mixer = new THREE.AnimationMixer(gltf.scene);
            mixer.clipAction(gltf.animations[0]).play();
          }
          setState("ready");
          setLoaded((n) => n + 1);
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
      const disposeTree = (root: THREE.Object3D | null) => root?.traverse((o) => {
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
      disposeTree(L.model);
      disposeTree(L.collider);
      L.overlay?.dispose();
      L.model = L.collider = L.overlay = null;
      L.scene = null;
      renderer.dispose();
      renderer.domElement.remove();
      if (url) URL.revokeObjectURL(url);
    };
  }, [assetId]);

  // the confidence overlay: load its picture once, then switch materials on and off
  useEffect(() => {
    const L = live.current;
    if (!overlayAssetId || !loaded) return;
    let cancelled = false;
    api.assetBlob(overlayAssetId).then(async (blob) => {
      const bmp = await createImageBitmap(blob);
      if (cancelled) return;
      const tex = new THREE.CanvasTexture(bmp as unknown as HTMLCanvasElement);
      tex.flipY = false; // glTF textures are not flipped
      tex.colorSpace = THREE.SRGBColorSpace;
      L.overlay?.dispose();
      L.overlay = tex;
      setLoaded((n) => n + 1);
    }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [overlayAssetId, loaded > 0]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const L = live.current;
    L.originals.forEach((orig, mesh) => {
      if (showOverlay && L.overlay) mesh.material = new THREE.MeshBasicMaterial({ map: L.overlay });
      else mesh.material = orig;
    });
  }, [showOverlay, loaded]);

  // exploded view and wind replay move whole parts
  useEffect(() => {
    const L = live.current;
    if (!L.model) return;
    const centre = new THREE.Vector3();
    L.home.forEach((p) => centre.add(p));
    if (L.home.size) centre.divideScalar(L.home.size);
    L.home.forEach((home, obj) => {
      const out = home.clone().sub(centre);
      obj.position.copy(home).addScaledVector(out, explode * 1.2);
      const o = offsets?.[obj.name];
      if (o) obj.position.add(new THREE.Vector3(o[0], o[1], o[2]).divideScalar(Math.max(metresPerUnit, 1e-6)));
    });
  }, [explode, offsets, metresPerUnit, loaded]);

  // collision shapes as wireframes
  useEffect(() => {
    const L = live.current;
    if (!colliderAssetId || !L.scene || !L.model) return;
    let cancelled = false;
    let added: THREE.Object3D | null = null;
    api.assetBlob(colliderAssetId).then(async (blob) => {
      const url = URL.createObjectURL(blob);
      try {
        const gltf = await new GLTFLoader().loadAsync(url);
        if (cancelled || !L.model) return;
        gltf.scene.traverse((o) => {
          const m = o as THREE.Mesh;
          if (m.isMesh) m.material = new THREE.MeshBasicMaterial({ color: 0x66e0a3, wireframe: true });
        });
        gltf.scene.scale.copy(L.model.scale);
        gltf.scene.position.copy(L.model.position);
        L.model.parent?.add(gltf.scene);
        added = gltf.scene;
        L.collider = added;
      } finally { URL.revokeObjectURL(url); }
    }).catch(() => undefined);
    return () => { cancelled = true; added?.removeFromParent(); L.collider = null; };
  }, [colliderAssetId, loaded > 0]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="viewer" ref={mount} aria-label="3D viewer">
      {state !== "ready" && (
        <div className="viewer-note">
          {state === "idle" && "Pick a finished job to see its model."}
          {state === "loading" && "Loading model…"}
          {state === "error" && "The model could not be loaded."}
          {state === "nogl" && "3D preview needs WebGL, which is turned off in this browser. You can still download the file."}
        </div>
      )}
    </div>
  );
}
