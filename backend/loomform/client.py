"""A small client for the Loomform API. The command line and the MCP server both use it, so
they get exactly what the web app gets: the same sign-in rules, limits and licence records."""
import argparse
import hashlib
import json
import mimetypes
import os
import sys
import time
from pathlib import Path

import httpx

TERMINAL = ("succeeded", "failed", "cancelled")
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024


class ApiError(RuntimeError):
    def __init__(self, status: int, detail):
        super().__init__(f"{status}: {detail}")
        self.status, self.detail = status, detail


def read_image(path: str | Path) -> tuple[str, bytes, str]:
    p = Path(path).expanduser()
    mime = IMAGE_TYPES.get(p.suffix.lower())
    if mime is None:
        raise ValueError("The picture must be a .png, .jpg or .webp file.")
    if not p.is_file():
        raise ValueError(f"No such file: {p}")
    if p.stat().st_size > MAX_IMAGE_BYTES:
        raise ValueError("The picture is larger than 10 MB.")
    return p.name, p.read_bytes(), mime


class LoomformClient:
    def __init__(self, base_url: str, token: str, http: httpx.Client | None = None, poll_seconds: float = 2.0):
        if not token.startswith("lf_"):
            raise ValueError("The token should start with lf_ (make one in the web app under Tokens).")
        self.http = http or httpx.Client(base_url=base_url.rstrip("/"), timeout=httpx.Timeout(120, connect=10))
        self.headers = {"Authorization": f"Bearer {token}"}
        self.poll = poll_seconds

    def _req(self, method: str, path: str, **kw):
        r = self.http.request(method, path, headers=self.headers, **kw)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail", r.text)
            except ValueError:
                detail = r.text
            raise ApiError(r.status_code, detail)
        return r

    def _json(self, method: str, path: str, **kw):
        r = self._req(method, path, **kw)
        return r.json() if r.content else None

    # ---- reads
    def me(self) -> dict: return self._json("GET", "/api/auth/me")
    def jobs(self) -> list[dict]: return self._json("GET", "/api/jobs")
    def job(self, job_id: str) -> dict: return self._json("GET", f"/api/jobs/{job_id}")

    def wait(self, job_id: str, timeout: float = 900.0) -> dict:
        """Poll until the job is finished, or is waiting for you, or the time is up."""
        end = time.monotonic() + timeout
        while True:
            j = self.job(job_id)
            if j["status"] in TERMINAL or j["status"] == "awaiting_approval" or time.monotonic() > end:
                return j
            time.sleep(self.poll)

    # ---- make things
    def _submit(self, path: str, image: str | None, prompt: str | None, data: dict | None = None) -> dict:
        files = None
        if image:
            name, body, mime = read_image(image)
            files = {"file": (name, body, mime)}
        form = {**(data or {}), **({"prompt": prompt} if prompt else {})}
        return self._json("POST", path, files=files, data=form)

    def generate(self, image: str | None = None, prompt: str | None = None, backend: str | None = None, seed: int | None = None) -> dict:
        d = {k: v for k, v in (("backend", backend), ("seed", seed)) if v is not None}
        return self._submit("/api/jobs", image, prompt, d)

    def approve(self, job_id: str, index: int) -> dict: return self._json("POST", f"/api/jobs/{job_id}/approve", json={"index": index})
    def regenerate(self, job_id: str) -> dict: return self._json("POST", f"/api/jobs/{job_id}/concepts/regenerate")
    def cancel(self, job_id: str) -> dict: return self._json("POST", f"/api/jobs/{job_id}/cancel")
    def finish(self, job_id: str, **options) -> dict: return self._json("POST", f"/api/jobs/{job_id}/finish", json=options)
    def props(self, job_id: str, **options) -> dict: return self._json("POST", f"/api/jobs/{job_id}/props", json=options)
    def wind_test(self, job_id: str, wind_ms: float, duration: float = 6.0) -> dict:
        return self._json("POST", f"/api/jobs/{job_id}/wind-test", json={"wind_ms": wind_ms, "duration": duration})

    def code(self, image: str | None = None, prompt: str | None = None) -> dict: return self._submit("/api/code", image, prompt)

    def parallax(self, image: str | None = None, parent_job_id: str | None = None, **options) -> dict:
        data = {"options": json.dumps(options)}
        if parent_job_id:
            data["parent_job_id"] = parent_job_id
        return self._submit("/api/parallax", image, None, data)

    def suggest_route(self, image: str) -> dict:
        name, body, mime = read_image(image)
        return self._json("POST", "/api/suggest-route", files={"file": (name, body, mime)})

    # ---- get things
    def asset(self, asset_id: str) -> bytes: return self._req("GET", f"/api/assets/{asset_id}").content

    def assets(self, job: dict, kind: str) -> list[dict]: return [a for a in job["assets"] if a["kind"] == kind]

    def download(self, job_id: str, kind: str, dest: Path) -> dict:
        job = self.job(job_id)
        found = self.assets(job, kind)
        if not found:
            raise ApiError(404, f"The job has no {kind!r} file. It has: {sorted({a['kind'] for a in job['assets']})}")
        data = self.asset(found[-1]["id"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        return {"path": str(dest), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "kind": kind}

    def check(self, job_id: str) -> dict:
        """Look at a finished job's files and say whether they look usable. Local checks only."""
        from .glb import validate_glb
        job = self.job(job_id)
        report: dict = {"job": job_id, "kind": job["kind"], "status": job["status"], "problems": [], "files": {}}
        if job["status"] != "succeeded":
            report["problems"].append(f"The job is {job['status']}.")
            return report
        for a in job["assets"]:
            if a["kind"] in ("glb", "lod0", "lod1", "lod2", "props_glb", "rigged_glb", "collider_glb"):
                try:
                    report["files"][a["kind"]] = {**validate_glb(self.asset(a["id"]), 200 * 1024 * 1024), "bytes": a["size"]}
                except ValueError as e:
                    report["problems"].append(f"{a['kind']}: {e}")
        pas = self.assets(job, "passport")
        if not pas:
            report["problems"].append("No licence passport.")
        else:
            p = json.loads(self.asset(pas[-1]["id"]))
            report["passport"] = {"components": [c["id"] for c in p["components"]], "simulated": bool(p.get("runtime", {}).get("simulated")),
                                  "commercial_ok": all(c.get("commercial_use") for c in p["components"])}
            if not report["passport"]["commercial_ok"]:
                report["problems"].append("A component in the passport is not cleared for commercial use.")
        rep = self.assets(job, "report")
        if rep:
            r = json.loads(self.asset(rep[-1]["id"]))
            if "game_ready" in r:
                report["game_ready"] = r["game_ready"]
                report["problems"] += r.get("warnings", [])
        report["ok"] = not report["problems"]
        return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="loomform-client", description="Command-line access to Loomform. Needs LOOMFORM_URL and LOOMFORM_TOKEN.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("whoami")
    sub.add_parser("jobs")
    g = sub.add_parser("generate"); g.add_argument("--image"); g.add_argument("--prompt"); g.add_argument("--backend"); g.add_argument("--wait", action="store_true")
    for n in ("status", "wait", "cancel", "check", "regenerate"):
        s = sub.add_parser(n); s.add_argument("job_id")
    a_ = sub.add_parser("approve"); a_.add_argument("job_id"); a_.add_argument("index", type=int)
    for n in ("finish", "props"):
        s = sub.add_parser(n); s.add_argument("job_id"); s.add_argument("--option", "-o", action="append", default=[], help="key=value, may repeat")
        s.add_argument("--wait", action="store_true")
    w = sub.add_parser("wind"); w.add_argument("job_id"); w.add_argument("wind_ms", type=float)
    c = sub.add_parser("code"); c.add_argument("--image"); c.add_argument("--prompt"); c.add_argument("--wait", action="store_true")
    p = sub.add_parser("parallax"); p.add_argument("--image"); p.add_argument("--parent"); p.add_argument("--wait", action="store_true")
    d = sub.add_parser("download"); d.add_argument("job_id"); d.add_argument("kind"); d.add_argument("dest")
    r = sub.add_parser("route"); r.add_argument("image")
    args = ap.parse_args(argv)
    url, token = os.environ.get("LOOMFORM_URL", ""), os.environ.get("LOOMFORM_TOKEN", "")
    if not url or not token:
        print("Set LOOMFORM_URL and LOOMFORM_TOKEN first.", file=sys.stderr)
        return 2

    def opts(items: list[str]) -> dict:
        out = {}
        for it in items:
            k, _, v = it.partition("=")
            try:
                out[k] = json.loads(v)
            except json.JSONDecodeError:
                out[k] = v
        return out

    cl = LoomformClient(url, token)
    try:
        if args.cmd == "whoami": res = cl.me()
        elif args.cmd == "jobs": res = cl.jobs()
        elif args.cmd == "generate": res = cl.generate(args.image, args.prompt, args.backend)
        elif args.cmd == "status": res = cl.job(args.job_id)
        elif args.cmd == "wait": res = cl.wait(args.job_id)
        elif args.cmd == "cancel": res = cl.cancel(args.job_id)
        elif args.cmd == "check": res = cl.check(args.job_id)
        elif args.cmd == "regenerate": res = cl.regenerate(args.job_id)
        elif args.cmd == "approve": res = cl.approve(args.job_id, args.index)
        elif args.cmd == "finish": res = cl.finish(args.job_id, **opts(args.option))
        elif args.cmd == "props": res = cl.props(args.job_id, **opts(args.option))
        elif args.cmd == "wind": res = cl.wind_test(args.job_id, args.wind_ms)
        elif args.cmd == "code": res = cl.code(args.image, args.prompt)
        elif args.cmd == "parallax": res = cl.parallax(args.image, args.parent)
        elif args.cmd == "download": res = cl.download(args.job_id, args.kind, Path(args.dest))
        else: res = cl.suggest_route(args.image)
        if getattr(args, "wait", False) and isinstance(res, dict) and "id" in res:
            res = cl.wait(res["id"])
    except (ApiError, ValueError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(res, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
