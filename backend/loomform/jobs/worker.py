"""Worker loop: `python -m loomform.jobs.worker`. Also used in-process for tests and dev."""
import logging
import os
import socket
import threading
import time

from ..config import get_settings
from ..context import AppContext, build_context
from ..state import gpu_stopped
from . import queue
from .pipeline import run_job

log = logging.getLogger("loomform.worker")


def new_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}-{threading.get_ident()}"


def run_once(ctx: AppContext, worker_id: str | None = None) -> str | None:
    """Claim and run one job. Returns the job id or None if nothing was done.
    Does nothing while the GPU stop switch is on."""
    worker_id = worker_id or new_worker_id()
    with ctx.db.session() as s:
        queue.requeue_stale(s, ctx.settings)
        queue.expire_awaiting(s, ctx.settings, ctx.storage)
        if gpu_stopped(s, ctx.settings):
            return None
        job = queue.claim_next(s, worker_id)
        job_id = job.id if job else None
    if job_id is None:
        return None
    run_job(ctx, job_id, worker_id)
    return job_id


def loop(ctx: AppContext, stop: threading.Event) -> None:
    wid = new_worker_id()
    while not stop.is_set():
        try:
            if run_once(ctx, wid) is None:
                stop.wait(ctx.settings.worker_poll_seconds)
        except Exception:
            log.exception("worker loop error")
            stop.wait(5)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    ctx = build_context(get_settings())
    stop = threading.Event()
    log.info("worker started; backends=%s", list(ctx.backends))
    try:
        loop(ctx, stop)
    except KeyboardInterrupt:
        stop.set()


if __name__ == "__main__":
    main()
