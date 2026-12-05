"""End-to-end smoke test over real HTTP.

  python scripts/smoke.py --spawn            start a throwaway local API (fake backend), test it, stop it
  python scripts/smoke.py --url https://...  test a deployed API (needs --email and LOOMFORM_SMOKE_PASSWORD)

Uses only the standard library plus httpx. It never prints secrets."""
import argparse
import io
import os
import socket
import subprocess
import sys
import tempfile
import time

import httpx

H = {"X-Requested-With": "loomform"}


def png() -> bytes:
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGBA", (128, 128), (30, 160, 90, 255)).save(out, format="PNG")
    return out.getvalue()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def check(cond: bool, msg: str) -> None:
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        sys.exit(1)


def run(base: str, email: str, password: str) -> None:
    c = httpx.Client(base_url=base, headers=H, timeout=30)
    check(c.get("/api/health").json() == {"status": "ok"}, "health")
    check(c.get("/api/jobs").status_code == 401, "jobs need sign-in")
    check(c.post("/api/auth/login", json={"email": email, "password": password}).status_code == 200, "sign in")
    r = c.post("/api/jobs", files={"file": ("a.png", png(), "image/png")})
    check(r.status_code == 201, "image job accepted")
    jid = r.json()["id"]
    for _ in range(60):
        job = c.get(f"/api/jobs/{jid}").json()
        if job["status"] in ("succeeded", "failed", "cancelled"):
            break
        time.sleep(0.5)
    check(job["status"] == "succeeded", f"job finished ({job['status']})")
    glb = next(a for a in job["assets"] if a["kind"] == "glb")
    data = c.get(f"/api/assets/{glb['id']}").content
    check(data[:4] == b"glTF", "GLB downloaded")
    passport = c.get(f"/api/assets/{next(a for a in job['assets'] if a['kind'] == 'passport')['id']}").json()
    check(passport["components"] != [], "licence passport has components")
    check(c.post("/api/auth/logout").status_code == 200, "sign out")
    check(c.get("/api/jobs").status_code == 401, "signed out")
    print("smoke test OK")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spawn", action="store_true")
    ap.add_argument("--url")
    ap.add_argument("--email", default="smoke@example.com")
    a = ap.parse_args()
    if a.spawn:
        tmp = tempfile.mkdtemp()
        pw = "smoke-test-password"
        env = {**os.environ, "LOOMFORM_DATA_DIR": tmp, "LOOMFORM_DATABASE_URL": f"sqlite:///{tmp}/db.sqlite3",
               "LOOMFORM_EMBEDDED_WORKER": "true", "LOOMFORM_ADMIN_PASSWORD": pw}
        subprocess.run([sys.executable, "-m", "loomform.cli", "create-admin", a.email], env=env, check=True)
        port = free_port()
        srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "loomform.main:app_factory", "--factory",
                                "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"], env=env)
        try:
            for _ in range(50):
                try:
                    httpx.get(f"http://127.0.0.1:{port}/api/health", timeout=1)
                    break
                except httpx.HTTPError:
                    time.sleep(0.2)
            run(f"http://127.0.0.1:{port}", a.email, pw)
        finally:
            srv.terminate()
            srv.wait(10)
    elif a.url:
        run(a.url.rstrip("/"), a.email, os.environ["LOOMFORM_SMOKE_PASSWORD"])
    else:
        ap.error("use --spawn or --url")


if __name__ == "__main__":
    main()
