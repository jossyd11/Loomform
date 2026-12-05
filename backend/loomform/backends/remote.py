"""Backends that send the work to a GPU worker over HTTP (see gpu_protocol.py).

Safety properties:
- Idempotent submit: the client_ref names the job and stage, so a retry never starts a second run.
- The remote id is remembered, so a resumed job reconnects instead of paying again.
- Cancel and the global stop switch reach the worker (best effort) and the job is released.
- Nothing from the worker is trusted: sizes are capped, files are structurally checked, and
  the components it reports must be a subset of what the backend declared (licence gate)."""
import contextlib
import io
import json
import logging
import time

import httpx
import numpy as np
from PIL import Image

from ..config import Settings
from ..glb import validate_glb
from ..gpu_protocol import TERMINAL, JobStatus, WorkerMeta, WorkRequest
from ..licensing import LicenceGateError
from .base import (Backend, BackendStatus, ConceptBackend, ConceptRequest, ConceptResult, DepthBackend,
                   DepthResult, Estimate, JobCancelled, JobRequest, Provenance, RunContext, RunResult)

log = logging.getLogger("loomform.remote")
MAX_PNG_BYTES = 30 * 1024 * 1024
MAX_CONCEPT_BYTES = 12 * 1024 * 1024
MAX_META_BYTES = 256 * 1024


class RemoteError(RuntimeError):
    pass


class RemoteWorkerMixin:
    """HTTP plumbing shared by every remote backend."""
    s: Settings
    task: str = "mesh"

    @property
    def _rkey(self) -> str:
        return f"remote_id:{self.task}"  # one remembered remote run per stage

    def _init_remote(self, settings: Settings, url: str, token: str, client: httpx.Client | None, sleep) -> None:
        if not url or not token:
            raise RuntimeError(f"The {self.id} backend needs a GPU worker URL and token "  # type: ignore[attr-defined]
                               "(LOOMFORM_GPU_WORKER_URL and LOOMFORM_GPU_WORKER_TOKEN, or the concept/depth variants).")
        if settings.env == "prod" and not url.startswith("https://"):
            raise RuntimeError("The GPU worker URL must use https:// in production.")
        self.s = settings
        self.sleep = sleep
        self.client = client or httpx.Client(base_url=url.rstrip("/"), timeout=httpx.Timeout(30, connect=10))
        self.headers = {"Authorization": f"Bearer {token}"}

    def check(self) -> BackendStatus:
        try:
            r = self.client.get("/v1/health", headers=self.headers, timeout=10)
            r.raise_for_status()
            h = r.json()
            if self.task not in (h.get("tasks") or [self.task]):
                return BackendStatus(False, f"worker does not offer the {self.task!r} task")
            return BackendStatus(bool(h.get("ok")), f"runner={h.get('runner')} version={h.get('version')}")
        except Exception as e:  # health must never raise
            return BackendStatus(False, f"worker unreachable: {type(e).__name__}")

    def _post(self, work: WorkRequest, image: bytes | None) -> str:
        files = {"image": ("input.png", image, "image/png")} if image else None
        r = self.client.post("/v1/jobs", headers=self.headers, files=files, data={"request": work.model_dump_json()})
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
        with contextlib.suppress(httpx.HTTPError):
            self.client.delete(f"/v1/jobs/{rid}", headers=self.headers, timeout=10)

    def _run_remote(self, work: WorkRequest, image: bytes | None, ctx: RunContext) -> tuple[str, JobStatus, float]:
        """Submit (or reconnect), wait, and return (remote id, final status, started time)."""
        rid = ctx.recall(self._rkey)
        if not rid:
            rid = self._post(work, image)
            ctx.remember(self._rkey, rid)
        started = time.monotonic()
        try:
            status = self._wait(rid, ctx, started)
        except JobCancelled:
            self._cancel(rid)
            ctx.remember(self._rkey, None)  # a resumed job (GPU stop) must start a fresh remote run
            ctx.charge(time.monotonic() - started)
            raise
        except RemoteError:
            ctx.charge(time.monotonic() - started)  # a timeout or a lost worker still cost GPU time
            raise
        if status.status != "succeeded":
            self._best_effort_delete(rid)
            ctx.remember(self._rkey, None)
            ctx.charge(status.gpu_seconds or (time.monotonic() - started))
            raise RemoteError(f"worker reported {status.status}: {status.error}")
        return rid, status, started

    def _read_meta(self, rid: str, declared: list[str]) -> WorkerMeta:
        try:
            meta = WorkerMeta.model_validate(json.loads(self._fetch(rid, "meta", MAX_META_BYTES)))
        except (ValueError, json.JSONDecodeError) as e:
            raise RemoteError(f"worker returned invalid metadata: {e}") from e
        extra = set(meta.components_used) - set(declared)
        if extra:
            raise LicenceGateError(f"worker used components this backend did not declare: {sorted(extra)}")
        return meta


def _runtime(meta: WorkerMeta, gpu: float, extra: dict | None = None) -> dict:
    return {"runner": meta.runner, "gpu_name": meta.gpu_name, "gpu_seconds": round(gpu, 2),
            "model_revisions": meta.model_revisions, "components_used": sorted(meta.components_used),
            "worker_settings": meta.settings, "simulated": meta.simulated, **(extra or {})}


class RemoteMeshBackend(RemoteWorkerMixin, Backend):
    id = "trellis2"
    version = "1"
    task = "mesh"
    accepts_text = False
    # Everything this backend may use. The worker must report a subset of this list.
    components = ["trellis2-code", "trellis2-4b-weights", "trellis-image-large-ss-decoder", "dinov3-vitl16",
                  "birefnet", "flexgemm", "cumesh", "o-voxel", "loomform-gpu-worker"]

    def __init__(self, settings: Settings, client: httpx.Client | None = None, sleep=time.sleep):
        self._init_remote(settings, settings.gpu_worker_url, settings.gpu_worker_token, client, sleep)

    def estimate(self, req: JobRequest) -> Estimate:
        return Estimate(self.s.gpu_estimate_seconds, self.s.gpu_estimate_seconds * self.s.gpu_usd_per_second)

    def provenance(self) -> Provenance:
        return Provenance(self.id, self.version, list(self.components), {
            "pipeline_type": self.s.mesh_pipeline_type, "texture_size": self.s.mesh_texture_size,
            "target_faces": self.s.mesh_target_faces, "exporter": "loomform-uvbake (no nvdiffrast)",
        })

    def _submit(self, req: JobRequest) -> str:
        return self._post(WorkRequest(client_ref=req.job_id, task="mesh", seed=req.seed, pipeline_type=self.s.mesh_pipeline_type,
                                      texture_size=self.s.mesh_texture_size, target_faces=self.s.mesh_target_faces), req.image_png)

    def run(self, req: JobRequest, ctx: RunContext) -> RunResult:
        if not req.image_png:
            raise RemoteError("This backend needs an image.")
        rid = ctx.recall(self._rkey)
        if not rid:
            rid = self._submit(req)
            ctx.remember(self._rkey, rid)
        started = time.monotonic()
        try:
            status = self._wait(rid, ctx, started)
        except JobCancelled:
            self._cancel(rid)
            ctx.remember(self._rkey, None)
            ctx.charge(time.monotonic() - started)
            raise
        except RemoteError:
            ctx.charge(time.monotonic() - started)
            raise
        if status.status != "succeeded":
            self._best_effort_delete(rid)
            ctx.remember(self._rkey, None)
            ctx.charge(status.gpu_seconds or (time.monotonic() - started))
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
        ctx.remember(self._rkey, None)
        gpu = meta.gpu_seconds or status.gpu_seconds or (time.monotonic() - started)
        return RunResult(glb=glb, gpu_seconds_used=gpu, notes=_runtime(meta, gpu, {"mesh": stats}),
                         extra_assets={"cutout": (cutout, "image/png")})


def concept_prompt(user_prompt: str) -> str:
    """Wrap the user's words so the picture suits image-to-3D: one object, whole, plain background."""
    return (f"{user_prompt.strip()}. A single object, centered, fully visible, three-quarter front view, "
            "plain light grey background, soft even studio lighting, no text, no people.")


class RemoteConceptBackend(RemoteWorkerMixin, ConceptBackend):
    id = "qwen-image"
    version = "1"
    task = "concepts"
    components = ["qwen-image-weights", "py-diffusers", "loomform-gpu-worker"]

    def __init__(self, settings: Settings, client: httpx.Client | None = None, sleep=time.sleep):
        self._init_remote(settings, settings.concept_worker_url or settings.gpu_worker_url,
                          settings.concept_worker_token or settings.gpu_worker_token, client, sleep)

    def estimate(self, req: ConceptRequest) -> Estimate:
        return Estimate(self.s.concept_estimate_seconds, self.s.concept_estimate_seconds * self.s.gpu_usd_per_second)

    def provenance(self) -> Provenance:
        return Provenance(self.id, self.version, list(self.components),
                          {"images": 4, "size": self.s.concept_image_size, "prompt_wrapper": "single object, plain background"})

    def run(self, req: ConceptRequest, ctx: RunContext) -> ConceptResult:
        work = WorkRequest(client_ref=f"{req.job_id}-c{req.round}", task="concepts", seed=req.seed,
                           prompt=concept_prompt(req.prompt), n_images=req.n, image_size=req.size)
        rid, status, started = self._run_remote(work, None, ctx)
        meta = self._read_meta(rid, self.components)
        images = []
        for i in range(req.n):
            data = self._fetch(rid, f"concept_{i}", MAX_CONCEPT_BYTES)
            try:
                with Image.open(io.BytesIO(data)) as im:
                    im.verify()
                    if im.format != "PNG" or min(im.size) < 64:
                        raise ValueError("not a usable PNG")
            except Exception as e:
                raise RemoteError("worker returned an invalid concept image") from e
            images.append(data)
        self._best_effort_delete(rid)
        ctx.remember(self._rkey, None)
        gpu = meta.gpu_seconds or status.gpu_seconds or (time.monotonic() - started)
        return ConceptResult(images=images, gpu_seconds_used=gpu, notes=_runtime(meta, gpu))


class RemoteDepthBackend(RemoteWorkerMixin, DepthBackend):
    id = "depth-anything-v2-small"
    version = "1"
    task = "depth"
    components = ["depth-anything-v2-small", "py-transformers", "loomform-gpu-worker"]

    def __init__(self, settings: Settings, client: httpx.Client | None = None, sleep=time.sleep):
        self._init_remote(settings, settings.depth_worker_url or settings.gpu_worker_url,
                          settings.depth_worker_token or settings.gpu_worker_token, client, sleep)

    def estimate(self) -> Estimate:
        return Estimate(self.s.depth_estimate_seconds, self.s.depth_estimate_seconds * self.s.gpu_usd_per_second)

    def provenance(self) -> Provenance:
        return Provenance(self.id, self.version, list(self.components), {"model": "Depth Anything V2 Small", "normalised": "min-max"})

    def run(self, job_id: str, image_png: bytes, ctx: RunContext) -> DepthResult:
        work = WorkRequest(client_ref=f"{job_id}-d", task="depth", seed=0)
        rid, status, started = self._run_remote(work, image_png, ctx)
        meta = self._read_meta(rid, self.components)
        data = self._fetch(rid, "depth", MAX_PNG_BYTES)
        try:
            with Image.open(io.BytesIO(data)) as im:
                depth = np.asarray(im.convert("L"), dtype=np.float32) / 255.0
        except Exception as e:
            raise RemoteError("worker returned an invalid depth map") from e
        self._best_effort_delete(rid)
        ctx.remember(self._rkey, None)
        gpu = meta.gpu_seconds or status.gpu_seconds or (time.monotonic() - started)
        return DepthResult(depth=depth, gpu_seconds_used=gpu, notes=_runtime(meta, gpu))
