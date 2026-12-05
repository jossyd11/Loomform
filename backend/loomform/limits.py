"""Per-user limits: jobs per day, GPU seconds per day, jobs running at once, storage."""
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from .config import Settings
from .models import Asset, Job, User

ACTIVE = ("queued", "running")


class LimitError(Exception):
    pass


@dataclass
class Limits:
    daily_jobs: int
    daily_gpu_seconds: int
    max_active_jobs: int
    storage_bytes: int


@dataclass
class Usage:
    jobs_today: int
    gpu_seconds_today: float
    active_jobs: int
    storage_bytes: int
    awaiting_jobs: int = 0


def limits_for(user: User, s: Settings) -> Limits:
    pick = lambda override, default: default if override is None else override  # noqa: E731
    return Limits(
        pick(user.daily_jobs, s.default_daily_jobs),
        pick(user.daily_gpu_seconds, s.default_daily_gpu_seconds),
        pick(user.max_active_jobs, s.default_max_active_jobs),
        pick(user.storage_bytes, s.default_storage_bytes),
    )


def usage_for(session: Session, user_id: str) -> Usage:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    charged = case((Job.status.in_(ACTIVE), Job.gpu_seconds_reserved), else_=Job.gpu_seconds_used)
    jobs_today, gpu = session.execute(
        select(func.count(Job.id), func.coalesce(func.sum(charged), 0.0)).where(Job.user_id == user_id, Job.created_at >= start)
    ).one()
    active = session.scalar(select(func.count(Job.id)).where(Job.user_id == user_id, Job.status.in_(ACTIVE))) or 0
    awaiting = session.scalar(select(func.count(Job.id)).where(Job.user_id == user_id, Job.status == "awaiting_approval")) or 0
    stored = session.scalar(select(func.coalesce(func.sum(Asset.size), 0)).where(Asset.user_id == user_id)) or 0
    return Usage(int(jobs_today), float(gpu), int(active), int(stored), int(awaiting))


def check_can_submit(session: Session, user: User, s: Settings, est_gpu_seconds: float, new_bytes: int,
                     existing_job: bool = False) -> None:
    """existing_job=True: the job is already counted today (for example when you approve a concept),
    so only the live limits are checked."""
    lim, use = limits_for(user, s), usage_for(session, user.id)
    if use.active_jobs >= lim.max_active_jobs:
        raise LimitError(f"You already have {use.active_jobs} jobs running or waiting. Wait for one to finish.")
    if not existing_job and use.awaiting_jobs >= s.max_awaiting_jobs:
        raise LimitError(f"You have {use.awaiting_jobs} jobs waiting for your approval. Approve or cancel one first.")
    if not existing_job and use.jobs_today >= lim.daily_jobs:
        raise LimitError(f"Daily job limit reached ({lim.daily_jobs}). It resets at 00:00 UTC.")
    if use.gpu_seconds_today + est_gpu_seconds > lim.daily_gpu_seconds:
        raise LimitError("Daily GPU time limit reached. It resets at 00:00 UTC.")
    if use.storage_bytes + new_bytes > lim.storage_bytes:
        raise LimitError("Storage limit reached. Delete old jobs to free space.")
