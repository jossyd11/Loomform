"""Phase 1 acceptance check: images in, GLBs out, each checked.

  python scripts/acceptance_phase1.py --spawn-fake --make-images /tmp/imgs
        Runs everything locally with the CPU fake worker (no GPU). Proves the plumbing only.

  LOOMFORM_ACCEPT_PASSWORD=... python scripts/acceptance_phase1.py --url https://loomform.example --email you@example.com --images a.png b.jpg c.png d.png e.png [--blender /path/to/blender]
        Runs against a real deployment with the TRELLIS.2 worker. This is the real "done when" test.

For each image it submits a job, waits, downloads the GLB, checks the structure, loads it with trimesh
(if installed), checks size and face counts, and optionally imports it in headless Blender."""
import argparse
import io
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

H = {"X-Requested-With": "loomform"}


def make_images(folder: Path, n: int = 5) -> list[Path]:
    from PIL import Image, ImageDraw
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    for i in range(n):
        img = Image.new("RGB", (512, 512), (235, 235, 235))
        d = ImageDraw.Draw(img)
        c = (40 + 40 * i, 90, 200 - 30 * i)
        if i % 2:
            d.ellipse([100, 100, 412, 412], fill=c)
        else:
            d.rectangle([110, 130, 400, 400], fill=c)
        p = folder / f"synthetic_{i}.png"
        img.save(p)
        out.append(p)
    return out


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_up(url: str, headers=None) -> None:
    for _ in range(60):
        try:
            httpx.get(url, timeout=1, headers=headers)
            return
        except httpx.HTTPError:
            time.sleep(0.25)
    sys.exit(f"{url} did not start")


def blender_check(blender: str, glb: Path) -> str:
    expr = f"import bpy; bpy.ops.wm.read_factory_settings(use_empty=True); bpy.ops.import_scene.gltf(filepath=r'{glb}'); print('OBJECTS', len([o for o in bpy.data.objects if o.type == 'MESH']))"
    r = subprocess.run([blender, "--background", "--python-expr", expr], capture_output=True, text=True, timeout=300)
    ok = r.returncode == 0 and "OBJECTS 1" in r.stdout
    return "ok" if ok else f"FAILED ({r.stderr.strip()[-120:] or r.stdout.strip()[-120:]})"


def run(base: str, email: str, password: str, images: list[Path], backend: str, blender: str | None, timeout: int,
        max_faces: int | None, max_mb: float | None) -> bool:
    from loomform.glb import validate_glb
    try:
        import trimesh
    except ImportError:
        trimesh = None
    c = httpx.Client(base_url=base, headers=H, timeout=60)
    assert c.post("/api/auth/login", json={"email": email, "password": password}).status_code == 200, "sign-in failed"
    rows, all_ok = [], True
    for img in images:
        mime = "image/jpeg" if img.suffix.lower() in (".jpg", ".jpeg") else "image/webp" if img.suffix.lower() == ".webp" else "image/png"
        r = c.post("/api/jobs", files={"file": (img.name, img.read_bytes(), mime)}, data={"backend": backend})
        if r.status_code != 201:
            rows.append((img.name, f"submit failed: {r.text[:80]}", "", "", "", ""))
            all_ok = False
            continue
        jid, t0 = r.json()["id"], time.time()
        while time.time() - t0 < timeout:
            job = c.get(f"/api/jobs/{jid}").json()
            if job["status"] in ("succeeded", "failed", "cancelled"):
                break
            time.sleep(2)
        if job["status"] != "succeeded":
            rows.append((img.name, f"{job['status']}: {job.get('error')}", "", "", "", ""))
            all_ok = False
            continue
        glb = c.get(f"/api/assets/{next(a['id'] for a in job['assets'] if a['kind'] == 'glb')}").content
        notes = []
        try:
            stats = validate_glb(glb, 10**9)
        except ValueError as e:
            rows.append((img.name, f"invalid GLB: {e}", "", "", "", ""))
            all_ok = False
            continue
        mb = len(glb) / 1e6
        if trimesh:
            try:
                scene = trimesh.load(io.BytesIO(glb), file_type="glb")
                notes.append("trimesh ok" if len(scene.geometry) >= 1 else "trimesh: no mesh")
            except Exception as e:
                notes.append(f"trimesh FAILED {type(e).__name__}")
                all_ok = False
        if max_faces and stats["faces"] > max_faces:
            notes.append(f"over {max_faces} faces")
            all_ok = False
        if max_mb and mb > max_mb:
            notes.append(f"over {max_mb} MB")
            all_ok = False
        if blender:
            with tempfile.NamedTemporaryFile(suffix=".glb", delete=False) as f:
                f.write(glb)
            res = blender_check(blender, Path(f.name))
            notes.append(f"blender {res}")
            all_ok &= res == "ok"
        rows.append((img.name, "succeeded", f"{stats['faces']:,}", f"{mb:.1f} MB", f"{time.time() - t0:.0f}s", "; ".join(notes)))
    print(f"{'image':24} {'result':28} {'faces':>10} {'size':>8} {'time':>6}  checks")
    for r in rows:
        print(f"{r[0]:24} {r[1][:28]:28} {r[2]:>10} {r[3]:>8} {r[4]:>6}  {r[5]}")
    print("\nALL PASSED" if all_ok else "\nSOME CHECKS FAILED")
    return all_ok


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spawn-fake", action="store_true")
    ap.add_argument("--url")
    ap.add_argument("--email", default="accept@example.com")
    ap.add_argument("--images", nargs="*", default=[])
    ap.add_argument("--make-images")
    ap.add_argument("--backend", default="trellis2")
    ap.add_argument("--blender")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--max-faces", type=int)
    ap.add_argument("--max-mb", type=float)
    a = ap.parse_args()
    imgs = [Path(p) for p in a.images]
    if a.make_images:
        imgs += make_images(Path(a.make_images))
    if not imgs:
        ap.error("give --images or --make-images")
    procs = []
    try:
        if a.spawn_fake:
            tmp = tempfile.mkdtemp()
            pw, token = "accept-test-password", "w" * 32
            wport, aport = free_port(), free_port()
            wenv = {**os.environ, "GPU_WORKER_TOKEN": token, "GPU_WORKER_RUNNER": "fake", "GPU_WORKER_DATA": f"{tmp}/gpu"}
            procs.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "gpu_worker.app:create_app", "--factory", "--host", "127.0.0.1", "--port", str(wport), "--log-level", "warning"], env=wenv))
            env = {**os.environ, "LOOMFORM_DATA_DIR": tmp, "LOOMFORM_DATABASE_URL": f"sqlite:///{tmp}/db.sqlite3",
                   "LOOMFORM_EMBEDDED_WORKER": "true", "LOOMFORM_ADMIN_PASSWORD": pw, "LOOMFORM_ENABLED_BACKENDS": "fake,trellis2",
                   "LOOMFORM_GPU_WORKER_URL": f"http://127.0.0.1:{wport}", "LOOMFORM_GPU_WORKER_TOKEN": token, "LOOMFORM_GPU_POLL_SECONDS": "0.3"}
            subprocess.run([sys.executable, "-m", "loomform.cli", "create-admin", a.email], env=env, check=True)
            procs.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "loomform.main:app_factory", "--factory", "--host", "127.0.0.1", "--port", str(aport), "--log-level", "warning"], env=env))
            wait_up(f"http://127.0.0.1:{wport}/v1/health", {"Authorization": f"Bearer {token}"})
            wait_up(f"http://127.0.0.1:{aport}/api/health")
            ok = run(f"http://127.0.0.1:{aport}", a.email, pw, imgs, a.backend, a.blender, a.timeout, a.max_faces, a.max_mb)
        elif a.url:
            ok = run(a.url.rstrip("/"), a.email, os.environ["LOOMFORM_ACCEPT_PASSWORD"], imgs, a.backend, a.blender, a.timeout, a.max_faces, a.max_mb)
        else:
            ap.error("use --spawn-fake or --url")
    finally:
        for p in procs:
            p.terminate()
            p.wait(10)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
