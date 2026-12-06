import { useEffect, useRef } from "react";
import * as THREE from "three";
import { api } from "./api";

// A live preview of the parallax effect in the browser. The server makes the final MP4 with its own
// renderer; this shader uses the same idea (look up the picture where the camera shift sends you,
// using the depth found there) and is a close approximation, not a pixel-for-pixel match.
const FRAG = `
precision highp float;
uniform sampler2D uColor; uniform sampler2D uDepth; uniform vec2 uShift; uniform float uFocus; varying vec2 vUv;
void main() {
  vec2 uv = vUv;
  for (int i = 0; i < 4; i++) {            // refine: the depth at the looked-up place decides how far to shift
    float d = texture2D(uDepth, uv).r;
    uv = vUv - uShift * (d - uFocus);
  }
  gl_FragColor = texture2D(uColor, clamp(uv, 0.0, 1.0));
}`;
const VERT = "varying vec2 vUv; void main(){ vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }";

export default function ParallaxPreview({ colorId, depthId, amplitude = 0.02, focus = 0.35 }: { colorId: string; depthId: string; amplitude?: number; focus?: number }) {
  const mount = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = mount.current;
    if (!el) return;
    let raf = 0, dead = false;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: false });
    } catch {
      el.textContent = "The live preview needs WebGL, which is turned off in this browser. The video above still plays.";
      return;
    }
    el.appendChild(renderer.domElement);
    const loader = async (id: string) => {
      const bmp = await createImageBitmap(await api.assetBlob(id));
      const t = new THREE.CanvasTexture(bmp as unknown as HTMLCanvasElement);
      t.flipY = true;
      return { t, w: bmp.width, h: bmp.height };
    };
    Promise.all([loader(colorId), loader(depthId)]).then(([c, d]) => {
      if (dead) return;
      const mat = new THREE.ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG,
        uniforms: { uColor: { value: c.t }, uDepth: { value: d.t }, uShift: { value: new THREE.Vector2() }, uFocus: { value: focus } } });
      const scene = new THREE.Scene();
      scene.add(new THREE.Mesh(new THREE.PlaneGeometry(2, 2), mat));
      const cam = new THREE.Camera();
      const w = Math.min(el.clientWidth || 480, 640);
      renderer.setSize(w, Math.round((w * c.h) / c.w));
      const start = performance.now();
      const loop = () => {
        const t = ((performance.now() - start) / 4000) * Math.PI * 2;
        mat.uniforms.uShift.value.set(Math.cos(t) * amplitude, -Math.sin(t) * amplitude);
        renderer.render(scene, cam);
        raf = requestAnimationFrame(loop);
      };
      loop();
    }).catch(() => undefined);
    return () => { dead = true; cancelAnimationFrame(raf); renderer.dispose(); renderer.domElement.remove(); };
  }, [colorId, depthId, amplitude, focus]);
  return <div ref={mount} className="parallax-live" aria-label="Live parallax preview" />;
}
