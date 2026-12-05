"""Database-backed job queue. Claiming is one atomic UPDATE, safe with many workers
on SQLite and Postgres. Jobs whose worker went silent are re-queued (resumable)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import Job


def claim_next(session: Session, worker_id: str) -> Job | None:
    now = datetime.now(timezone.utc)
    ids = session.scalars(select(Job.id).where(Job.status == "queued").order_by(Job.created_at).limit(5)).all()
    for jid in ids:
        res = session.execute(
            update(Job)
            .where(Job.id == jid, Job.status == "queued")
            .values(status="running", locked_by=worker_id, locked_at=now, attempts=Job.attempts + 1, started_at=now)
        )
        if res.rowcount == 1:
            session.commit()
            session.expire_all()
            return session.get(Job, jid)
    session.rollback()
    return None


def heartbeat(session: Session, job_id: str, worker_id: str) -> None:
    session.execute(update(Job).where(Job.id == job_id, Job.locked_by == worker_id).values(locked_at=datetime.now(timezone.utc)))


def requeue_stale(session: Session, settings: Settings) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=settings.stale_lock_seconds)
    n = 0
    for job in session.scalars(select(Job).where(Job.status == "running", Job.locked_at < cutoff)).all():
        if job.attempts >= settings.max_attempts:
            job.status, job.error = "failed", "The worker stopped responding too many times."
            job.finished_at = datetime.now(timezone.utc)
            job.gpu_seconds_used = job.gpu_seconds_reserved
        else:
            job.status, job.locked_by, job.locked_at = "queued", None, None
        n += 1
    session.commit()
    return n


def expire_awaiting(session: Session, settings: Settings, storage) -> int:
    """Concept pictures nobody approved for a few days are cancelled and their files removed."""
    from ..models import Asset
    cutoff = datetime.now(timezone.utc) - timedelta(hours=settings.awaiting_ttl_hours)
    n = 0
    for job in session.scalars(select(Job).where(Job.status == "awaiting_approval", Job.created_at < cutoff)).all():
        for a in session.scalars(select(Asset).where(Asset.job_id == job.id, Asset.kind == "concept")).all():
            storage.delete(a.storage_key)
            session.delete(a)
        job.status, job.stage, job.error = "cancelled", "cancelled", "Nobody approved a concept in time, so the job was cancelled."
        job.finished_at = datetime.now(timezone.utc)
        n += 1
    session.commit()
    return n
