"""A backend that sends the work to a GPU worker over HTTP (see gpu_protocol.py).

Safety properties:
- Idempotent submit: the Loomform job id is the client_ref, so a retry never starts a second run.
- The remote id is remembered, so a resumed job reconnects instead of paying again.
- Cancel and the global stop switch reach the worker (best effort) and the job is released.
- Nothing from the worker is trusted: sizes are capped, the GLB is structurally checked, and
  the components it reports must be a subset of what this backend declared (licence gate)."""
import json
import logging
import time

import httpx

from ..config import Settings
from ..glb import validate_glb
from ..gpu_protocol import TERMINAL, JobStatus, WorkerMeta, WorkRequest
from ..licensing import LicenceGateError
from .base import Backend, BackendStatus, Estimate, JobCancelled, JobRequest, Provenance, RunContext, RunResult

log = logging.getLogger("loomform.remote")
MAX_PNG_BYTES = 30 * 1024 * 1024
MAX_META_BYTES = 256 * 1024


class RemoteError(RuntimeError):
    pass


class RemoteMeshBackend(Backend):
    id = "trellis2"
    version = "1"
    # Everything this backend may use. The worker must report a subset of this list.
    components = ["trellis2-code", "trellis2-4b-weights", "trellis-image-large-ss-decoder", "dinov3-vitl16",
                  "birefnet", "flexgemm", "cumesh", "o-voxel", "loomform-gpu-worker"]

    def __init__(self, settings: Settings, client: httpx.Client | None = None, sleep=time.sleep):
        if not settings.gpu_worker_url or not settings.gpu_worker_token:
            raise RuntimeError("The trellis2 backend needs LOOMFORM_GPU_WORKER_URL and LOOMFORM_GPU_WORKER_TOKEN.")
        if settings.env == "prod" and not settings.gpu_worker_url.startswith("https://"):
            raise RuntimeError("LOOMFORM_GPU_WORKER_URL must use https:// in production.")
        self.s = settings
        self.sleep = sleep
        self.client = client or httpx.Client(base_url=settings.gpu_worker_url.rstrip("/"), timeout=httpx.Timeout(30, connect=10))
        self.headers = {"Authorization": f"Bearer {settings.gpu_worker_token}"}

    # -- interface -----------------------------------------------------------------
    def check(self) -> BackendStatus:
        try:
            r = self.client.get("/v1/health", headers=self.headers, timeout=10)
            r.raise_for_status()
            h = r.json()
            return BackendStatus(bool(h.get("ok")), f"runner={h.get('runner')} version={h.get('version')}")
        except Exception as e:  # health must never raise
            return BackendStatus(False, f"worker unreachable: {type(e).__name__}")

    def estimate(self, req: JobRequest) -> Estimate:
        return Estimate(self.s.gpu_estimate_seconds, self.s.gpu_estimate_seconds * self.s.gpu_usd_per_second)

    def provenance(self) -> Provenance:
        return Provenance(self.id, self.version, list(self.components), {
            "pipeline_type": self.s.mesh_pipeline_type, "texture_size": self.s.mesh_texture_size,
            "target_faces": self.s.mesh_target_faces, "exporter": "loomform-uvbake (no nvdiffrast)",
        })

    def run(self, req: JobRequest, ctx: RunContext) -> RunResult:
        if not req.image_png:
            raise RemoteError("This backend needs an image. Text input arrives in Phase 2.")
        rid = ctx.recall("remote_id")
        if not rid:
            rid = self._submit(req)
            ctx.remember("remote_id", rid)
        started = time.monotonic()
        try:
            status = self._wait(rid, ctx, started)
        except JobCancelled:
            self._cancel(rid)
            ctx.remember("remote_id", None)  # a resumed job (GPU stop) must start a fresh remote run
            raise
        if status.status != "succeeded":
            self._best_effort_delete(rid)
            raise RemoteError(f"worker reported {status.status}: {status.error}")
        glb = self._fetch(rid, "glb", self.s.max_glb_bytes)
        meta_raw = self._fetch(rid, "meta", MAX_META_BYTES)
        cutout = self._fetch(rid, "cutout", MAX_PNG_BYTES)
        try:
            stats = validate_glb(glb, self.s.max_glb_bytes, self.s.max_glb_faces)
            meta = WorkerMeta.model_validate(json.loads(meta_raw))
        except (ValueError, json.JSONDecodeError) as e:
            raise RemoteError(f"worker returned an invalid result: {e}") from e
        extra = set(meta.components_used) - set(self.components)
        if extra:
            raise LicenceGateError(f"worker used components this backend did not declare: {sorted(extra)}")
        if cutout[:8] != b"\x89PNG\r\n\x1a\n":
            raise RemoteError("worker returned an invalid cut-out image")
        self._best_effort_delete(rid)
        gpu = meta.gpu_seconds or status.gpu_seconds or (time.monotonic() - started)
        runtime = {"runner": meta.runner, "gpu_name": meta.gpu_name, "gpu_seconds": round(gpu, 2),
                   "model_revisions": meta.model_revisions, "components_used": sorted(meta.components_used),
                   "worker_settings": meta.settings, "mesh": stats, "simulated": meta.simulated}
        return RunResult(glb=glb, gpu_seconds_used=gpu, notes=runtime, extra_assets={"cutout": (cutout, "image/png")})

    # -- HTTP helpers --------------------------------------------------------------
    def _submit(self, req: JobRequest) -> str:
        body = WorkRequest(client_ref=req.job_id, seed=req.seed, pipeline_type=self.s.mesh_pipeline_type,
                           texture_size=self.s.mesh_texture_size, target_faces=self.s.mesh_target_faces)
        r = self.client.post("/v1/jobs", headers=self.headers,
                             files={"image": ("input.png", req.image_png, "image/png")},
                             data={"request": body.model_dump_json()})
        if r.status_code not in (200, 202):
            raise RemoteError(f"worker refused the job ({r.status_code})")
        return str(r.json()["id"])

    def _wait(self, rid: str, ctx: RunContext, started: float) -> JobStatus:
        errors = 0
        while True:
            ctx.checkpoint()
            if time.monotonic() - started > self.s.gpu_job_timeout_seconds:
                self._cancel(rid)
                raise RemoteError("the GPU worker took too long")
            try:
                r = self.client.get(f"/v1/jobs/{rid}", headers=self.headers)
                r.raise_for_status()
                st = JobStatus.model_validate(r.json())
                errors = 0
            except (httpx.HTTPError, ValueError) as e:
                errors += 1
                log.warning("poll error %s/%s: %s", errors, self.s.gpu_max_poll_errors, type(e).__name__)
                if errors >= self.s.gpu_max_poll_errors:
                    raise RemoteError("lost contact with the GPU worker") from e
                self.sleep(self.s.gpu_poll_seconds)
                continue
            ctx.report(st.stage or st.status, min(max(st.progress, 0.0), 1.0))
            if st.status in TERMINAL:
                return st
            self.sleep(self.s.gpu_poll_seconds)

    def _fetch(self, rid: str, name: str, cap: int) -> bytes:
        with self.client.stream("GET", f"/v1/jobs/{rid}/files/{name}", headers=self.headers) as r:
            if r.status_code != 200:
                raise RemoteError(f"could not fetch {name} ({r.status_code})")
            out = bytearray()
            for chunk in r.iter_bytes():
                out += chunk
                if len(out) > cap:
                    raise RemoteError(f"{name} is larger than the allowed {cap} bytes")
            return bytes(out)

    def _cancel(self, rid: str) -> None:
        try:
            self.client.post(f"/v1/jobs/{rid}/cancel", headers=self.headers, timeout=10)
        except httpx.HTTPError:
            log.warning("could not cancel remote job %s; the worker's own timeout will stop it", rid)

    def _best_effort_delete(self, rid: str) -> None:
        try:
            self.client.delete(f"/v1/jobs/{rid}", headers=self.headers, timeout=10)
        except httpx.HTTPError:
            pass
