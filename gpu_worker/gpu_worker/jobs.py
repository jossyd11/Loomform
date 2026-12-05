"""One-at-a-time job manager for the worker. A GPU holds one job; others wait in a queue."""
import hashlib
import logging
import queue
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from loomform.gpu_protocol import JobStatus, WorkRequest

from .runners.base import Cancelled, Runner

log = logging.getLogger("gpu_worker")
KEEP_SECONDS = 3600


@dataclass
class Job:
    id: str
    req: WorkRequest
    dir: Path
    status: str = "queued"
    stage: str = ""
    progress: float = 0.0
    error: str | None = None
    gpu_seconds: float | None = None
    cancel: threading.Event = field(default_factory=threading.Event)
    finished_at: float | None = None


class JobManager:
    def __init__(self, runners: dict[str, Runner], root: Path, max_queue: int = 8):
        self.runners, self.root = runners, root
        root.mkdir(parents=True, exist_ok=True)
        self.jobs: dict[str, Job] = {}
        self.by_ref: dict[str, str] = {}
        self.lock = threading.Lock()
        self.q: queue.Queue[str | None] = queue.Queue(maxsize=max_queue)
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def submit(self, req: WorkRequest, image_png: bytes | None) -> tuple[Job, bool]:
        """Returns (job, created). The same client_ref returns the existing job."""
        with self.lock:
            self._sweep()
            existing = self.by_ref.get(req.client_ref)
            if existing and existing in self.jobs:
                old = self.jobs[existing]
                if old.status not in ("cancelled", "failed"):
                    return old, False
                old.cancel.set()  # a retry after a cancel or failure is a new run
                self.jobs.pop(existing, None)
                shutil.rmtree(old.dir, ignore_errors=True)
            if self.q.full():
                raise BufferError("worker queue is full")
            jid = uuid.uuid4().hex
            d = self.root / jid
            d.mkdir(parents=True)
            if image_png:
                (d / "input.png").write_bytes(image_png)
            job = Job(jid, req, d)
            self.jobs[jid], self.by_ref[req.client_ref] = job, jid
            self.q.put_nowait(jid)
            return job, True

    def get(self, jid: str) -> Job | None:
        return self.jobs.get(jid)

    def status(self, job: Job) -> JobStatus:
        return JobStatus(id=job.id, status=job.status, stage=job.stage, progress=job.progress,
                         error=job.error, gpu_seconds=job.gpu_seconds)

    def cancel(self, job: Job) -> None:
        job.cancel.set()
        with self.lock:
            if job.status == "queued":
                job.status, job.finished_at = "cancelled", time.time()

    def delete(self, job: Job) -> None:
        job.cancel.set()
        with self.lock:
            self.jobs.pop(job.id, None)
            self.by_ref.pop(job.req.client_ref, None)
        shutil.rmtree(job.dir, ignore_errors=True)

    def stop(self) -> None:
        self.q.put(None)

    def _sweep(self) -> None:
        now = time.time()
        for j in [j for j in self.jobs.values() if j.finished_at and now - j.finished_at > KEEP_SECONDS]:
            self.jobs.pop(j.id, None)
            self.by_ref.pop(j.req.client_ref, None)
            shutil.rmtree(j.dir, ignore_errors=True)

    def _loop(self) -> None:
        while True:
            jid = self.q.get()
            if jid is None:
                return
            job = self.jobs.get(jid)
            if job is None or job.status != "queued":
                continue
            job.status = "running"
            t0 = time.monotonic()

            def progress(stage: str, p: float, job=job) -> None:
                job.stage, job.progress = stage, p

            def check_cancel(job=job) -> None:
                if job.cancel.is_set():
                    raise Cancelled()

            try:
                runner = self.runners[job.req.task]
                inp = job.dir / "input.png"
                out = runner.run(job.req, inp.read_bytes() if inp.exists() else None, progress, check_cancel)
                for name, data in out.files.items():
                    (job.dir / name).write_bytes(data)
                (job.dir / "meta").write_text(out.meta.model_dump_json())
                job.gpu_seconds = out.meta.gpu_seconds
                job.status, job.stage, job.progress = "succeeded", "done", 1.0
            except Cancelled:
                job.status, job.stage = "cancelled", "cancelled"
            except Exception as e:  # report a short message; the full trace stays in this worker's log
                log.exception("job %s failed", job.id)
                job.status, job.stage, job.error = "failed", "failed", f"{type(e).__name__}"
            finally:
                job.gpu_seconds = job.gpu_seconds if job.gpu_seconds is not None else time.monotonic() - t0
                job.finished_at = time.time()
