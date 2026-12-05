"""Runs one job. The wrapper owns the things every kind shares: cancel, the GPU stop switch,
approval pauses, failure messages. The work itself lives in loomform/pipelines/<kind>.py.
Each finished stage is recorded in job.state, so an interrupted job resumes where it stopped."""
import logging
from datetime import datetime, timezone

from ..context import AppContext
from ..licensing import LicenceGateError
from ..models import Job
from ..pipelines import pipeline_for
from ..pipelines.io import AwaitApproval, JobFailed, JobIO, Stop

log = logging.getLogger("loomform.pipeline")


def run_job(ctx: AppContext, job_id: str, worker_id: str) -> str:
    """Returns the final status: succeeded | failed | cancelled | queued (stopped, will resume)
    | awaiting_approval."""
    with ctx.db.session() as s:
        job = s.get(Job, job_id)
        s.expunge(job)
    io = JobIO(ctx, job, worker_id)
    try:
        pipeline_for(job.kind)(io)
        return "succeeded"
    except AwaitApproval:
        io.update(status="awaiting_approval", stage="awaiting_approval", locked_by=None, locked_at=None,
                  attempts=max(0, job.attempts - 1))
        return "awaiting_approval"
    except Stop as stop:
        if stop.reason == "cancel":
            io.update(status="cancelled", stage="cancelled", finished_at=datetime.now(timezone.utc),
                      locked_by=None, locked_at=None)
            return "cancelled"
        with ctx.db.session() as s:  # GPU stop switch: back to the queue, and the attempt does not count
            j = s.get(Job, job_id)
            j.status, j.locked_by, j.locked_at = "queued", None, None
            j.attempts = max(0, j.attempts - 1)
        return "queued"
    except LicenceGateError as e:
        log.warning("job %s blocked by licence gate: %s", job_id, e)
        _fail(ctx, job_id, f"Blocked by the licence gate: {e}")
    except JobFailed as e:
        _fail(ctx, job_id, str(e))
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
