"""Runs one job through its stages. Each finished stage is recorded in job.state, so a
job that is interrupted (worker crash, GPU stop switch) resumes where it stopped."""
import logging
from datetime import datetime, timezone

from ..backends.base import JobCancelled, JobRequest, RunContext
from ..context import AppContext
from ..licensing import LicenceGateError, build_passport, passport_bytes
from ..models import Asset, Job, new_id
from ..state import gpu_stopped
from ..storage import sha256_bytes
from . import queue

log = logging.getLogger("loomform.pipeline")
STAGES = ["licence_gate", "generate", "passport"]


class _Stop(JobCancelled):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason  # "cancel" | "gpu_stop"


def _set(ctx: AppContext, job_id: str, **values) -> None:
    with ctx.db.session() as s:
        job = s.get(Job, job_id)
        for k, v in values.items():
            setattr(job, k, v)


def _mark_state(ctx: AppContext, job_id: str, key: str, value) -> None:
    with ctx.db.session() as s:
        job = s.get(Job, job_id)
        job.state = {**job.state, key: value}  # new dict so SQLAlchemy sees the change


def _store(ctx: AppContext, job: Job, kind: str, data: bytes, content_type: str, ext: str) -> str:
    aid = new_id()
    key = f"{job.user_id}/{job.id}/{aid}.{ext}"
    ctx.storage.put(key, data, content_type)
    with ctx.db.session() as s:
        s.add(Asset(id=aid, user_id=job.user_id, job_id=job.id, kind=kind, storage_key=key,
                    content_type=content_type, size=len(data), sha256=sha256_bytes(data)))
    return aid


def run_job(ctx: AppContext, job_id: str, worker_id: str) -> str:
    """Returns the final status: succeeded | failed | cancelled | queued (stopped, will resume)."""
    with ctx.db.session() as s:
        job = s.get(Job, job_id)
        s.expunge(job)
    state = dict(job.state)

    def checkpoint() -> None:
        with ctx.db.session() as s:
            fresh = s.get(Job, job_id)
            if fresh.cancel_requested:
                raise _Stop("cancel")
            if gpu_stopped(s, ctx.settings):
                raise _Stop("gpu_stop")
            queue.heartbeat(s, job_id, worker_id)

    try:
        backend = ctx.backends.get(job.backend)
        if backend is None:
            raise LicenceGateError(f"backend {job.backend!r} is not enabled")
        prov = backend.provenance()

        checkpoint()
        if "licence_gate" not in state:
            _set(ctx, job_id, stage="licence_gate", progress=0.05)
            comps = ctx.register.gate(prov.components)
            _mark_state(ctx, job_id, "licence_gate", [c["id"] for c in comps])
            state["licence_gate"] = [c["id"] for c in comps]
        components = ctx.register.gate(prov.components)

        if "glb_asset" not in state:
            image = None
            if job.input_asset_id:
                with ctx.db.session() as s:
                    key = s.get(Asset, job.input_asset_id).storage_key
                image = ctx.storage.get(key)
            req = JobRequest(job.id, job.input_type, job.prompt, image, job.seed, job.params,
                             extras={"passport_id": job.id, "components": [c["id"] for c in components]})

            def report(label: str, p: float) -> None:
                _set(ctx, job_id, stage=label, progress=0.1 + 0.8 * p)

            def remember(key: str, value) -> None:
                _mark_state(ctx, job_id, f"note:{key}", value)
                state[f"note:{key}"] = value

            result = backend.run(req, RunContext(report=report, checkpoint=checkpoint, remember=remember,
                                                 recall=lambda key: state.get(f"note:{key}")))
            checkpoint()
            for kind, (data, ctype) in result.extra_assets.items():
                _store(ctx, job, kind, data, ctype, ctype.split("/")[-1].replace("gltf-binary", "glb"))
            aid = _store(ctx, job, "glb", result.glb, "model/gltf-binary", "glb")
            _mark_state(ctx, job_id, "runtime", result.notes)
            state["runtime"] = result.notes
            _mark_state(ctx, job_id, "glb_asset", aid)
            _set(ctx, job_id, gpu_seconds_used=result.gpu_seconds_used, progress=0.92)
            state["glb_asset"] = aid

        if "passport_asset" not in state:
            checkpoint()
            _set(ctx, job_id, stage="passport", progress=0.95)
            with ctx.db.session() as s:
                glb = s.get(Asset, state["glb_asset"])
                glb_sha, glb_size = glb.sha256, glb.size
                in_sha = s.get(Asset, job.input_asset_id).sha256 if job.input_asset_id else None
            runtime = state.get("runtime") or {}
            used = runtime.get("components_used")
            if used is not None:  # the passport lists what actually ran, not everything the backend could use
                components = [c for c in components if c["id"] in used]
            passport = build_passport(
                job_id=job.id, input_type=job.input_type, input_sha256=in_sha, prompt=job.prompt,
                backend_id=prov.backend_id, backend_version=prov.backend_version, seed=job.seed,
                settings={**prov.settings, **job.params}, components=components,
                outputs={"glb_sha256": glb_sha, "glb_bytes": glb_size},
                runtime=state.get("runtime") or {},
            )
            aid = _store(ctx, job, "passport", passport_bytes(passport), "application/json", "json")
            _mark_state(ctx, job_id, "passport_asset", aid)

        _set(ctx, job_id, status="succeeded", stage="done", progress=1.0, finished_at=datetime.now(timezone.utc),
             locked_by=None, locked_at=None, error=None)
        return "succeeded"

    except _Stop as stop:
        if stop.reason == "cancel":
            _set(ctx, job_id, status="cancelled", stage="cancelled", finished_at=datetime.now(timezone.utc),
                 locked_by=None, locked_at=None)
            return "cancelled"
        # GPU stop switch: put the job back; the attempt does not count.
        with ctx.db.session() as s:
            j = s.get(Job, job_id)
            j.status, j.locked_by, j.locked_at = "queued", None, None
            j.attempts = max(0, j.attempts - 1)
        return "queued"
    except LicenceGateError as e:
        log.warning("job %s blocked by licence gate: %s", job_id, e)
        _fail(ctx, job_id, f"Blocked by the licence gate: {e}")
        return "failed"
    except Exception:
        log.exception("job %s failed", job_id)
        _fail(ctx, job_id, "Generation failed. The operator can find details in the server log.")
        return "failed"


def _fail(ctx: AppContext, job_id: str, message: str) -> None:
    with ctx.db.session() as s:
        j = s.get(Job, job_id)
        j.status, j.stage, j.error = "failed", "failed", message
        j.finished_at = datetime.now(timezone.utc)
        j.locked_by = j.locked_at = None
        j.gpu_seconds_used = max(j.gpu_seconds_used, 0.0)
