"""What a pipeline can do while it runs a job: report progress, check for cancel or stop,
keep resumable state, store assets, read inputs, and write the licence passport."""
from datetime import datetime, timezone

from sqlalchemy import select

from ..backends.base import JobCancelled
from ..context import AppContext
from ..jobs import queue
from ..licensing import build_passport, passport_bytes
from ..models import Asset, Job, new_id
from ..state import gpu_stopped
from ..storage import sha256_bytes


class Stop(JobCancelled):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason  # "cancel" | "gpu_stop"


class AwaitApproval(Exception):
    """Raised by a pipeline that needs the user to decide something before it can go on."""


class JobFailed(Exception):
    """A failure whose message is safe to show to the user."""


class JobIO:
    def __init__(self, ctx: AppContext, job: Job, worker_id: str):
        self.ctx, self.job, self.worker_id = ctx, job, worker_id
        self.state: dict = dict(job.state or {})

    # ---- control ---------------------------------------------------------------
    def checkpoint(self) -> None:
        with self.ctx.db.session() as s:
            fresh = s.get(Job, self.job.id)
            if fresh.cancel_requested:
                raise Stop("cancel")
            if gpu_stopped(s, self.ctx.settings):
                raise Stop("gpu_stop")
            queue.heartbeat(s, self.job.id, self.worker_id)

    def report(self, stage: str, progress: float) -> None:
        self.update(stage=stage, progress=min(max(progress, 0.0), 0.99))

    def update(self, **values) -> None:
        with self.ctx.db.session() as s:
            job = s.get(Job, self.job.id)
            for k, v in values.items():
                setattr(job, k, v)
        for k, v in values.items():
            setattr(self.job, k, v)

    def add_gpu_seconds(self, seconds: float) -> None:
        with self.ctx.db.session() as s:
            job = s.get(Job, self.job.id)
            job.gpu_seconds_used = (job.gpu_seconds_used or 0.0) + max(seconds, 0.0)

    # ---- resumable state -------------------------------------------------------
    def has(self, key: str) -> bool:
        return key in self.state

    def get(self, key: str, default=None):
        return self.state.get(key, default)

    def set(self, key: str, value) -> None:
        with self.ctx.db.session() as s:
            job = s.get(Job, self.job.id)
            job.state = {**job.state, key: value}  # new dict so SQLAlchemy sees the change
        self.state[key] = value

    def remember(self, key: str, value) -> None:
        self.set(f"note:{key}", value)

    def recall(self, key: str):
        return self.state.get(f"note:{key}")

    # ---- assets ----------------------------------------------------------------
    def store(self, kind: str, data: bytes, content_type: str, ext: str) -> str:
        aid = new_id()
        key = f"{self.job.user_id}/{self.job.id}/{aid}.{ext}"
        self.ctx.storage.put(key, data, content_type)
        with self.ctx.db.session() as s:
            s.add(Asset(id=aid, user_id=self.job.user_id, job_id=self.job.id, kind=kind, storage_key=key,
                        content_type=content_type, size=len(data), sha256=sha256_bytes(data)))
        return aid

    def asset_info(self, asset_id: str) -> Asset:
        with self.ctx.db.session() as s:
            a = s.get(Asset, asset_id)
            s.expunge(a)
            return a

    def read_asset(self, asset_id: str) -> bytes:
        return self.ctx.storage.get(self.asset_info(asset_id).storage_key)

    def assets_of(self, job_id: str, kind: str) -> list[Asset]:
        with self.ctx.db.session() as s:
            rows = s.scalars(select(Asset).where(Asset.job_id == job_id, Asset.kind == kind).order_by(Asset.created_at)).all()
            for r in rows:
                s.expunge(r)
            return list(rows)

    def input_image(self) -> bytes | None:
        return self.read_asset(self.job.input_asset_id) if self.job.input_asset_id else None

    def parent(self) -> Job:
        if not self.job.parent_job_id:
            raise JobFailed("This job needs a parent job.")
        with self.ctx.db.session() as s:
            p = s.get(Job, self.job.parent_job_id)
            if p is None or p.user_id != self.job.user_id:
                raise JobFailed("The parent job no longer exists.")
            s.expunge(p)
            return p

    def parent_asset(self, kind: str) -> Asset | None:
        p = self.parent()
        rows = self.assets_of(p.id, kind)
        return rows[-1] if rows else None

    # ---- passport --------------------------------------------------------------
    def write_passport(self, *, components: list[dict], backend_id: str, backend_version: str, settings: dict,
                       outputs: dict, runtime: dict | None = None, input_sha256: str | None = None) -> str:
        used = (runtime or {}).get("components_used")
        if used is not None:  # list what actually ran, not everything the backend could use
            components = [c for c in components if c["id"] in used]
        passport = build_passport(
            job_id=self.job.id, input_type=self.job.input_type, input_sha256=input_sha256, prompt=self.job.prompt,
            backend_id=backend_id, backend_version=backend_version, seed=self.job.seed, settings=settings,
            components=components, outputs=outputs, runtime=runtime or {}, kind=self.job.kind)
        return self.store("passport", passport_bytes(passport), "application/json", "json")

    def input_sha256(self) -> str | None:
        return self.asset_info(self.job.input_asset_id).sha256 if self.job.input_asset_id else None

    def finish(self) -> None:
        self.update(status="succeeded", stage="done", progress=1.0, finished_at=datetime.now(timezone.utc),
                    locked_by=None, locked_at=None, error=None)
