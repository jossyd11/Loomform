from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import blender
from ..context import AppContext
from ..models import Asset, Job, User, new_id
from .deps import current_user, get_ctx, get_db
from .jobs import check_limits, job_view, own_job, refuse_if_stopped

router = APIRouter(prefix="/api", tags=["finishing"])


class FinishOptions(BaseModel):
    lod0_faces: int = Field(40_000, ge=1_000, le=200_000)
    lod1_faces: int = Field(10_000, ge=200, le=100_000)
    lod2_faces: int = Field(2_500, ge=50, le=50_000)
    max_texture: int = Field(2048, ge=256, le=4096)
    max_mb: float = Field(5.0, ge=0.05, le=100.0)
    project_source: bool = True
    collider: Literal["hull", "box", "decomposed"] = "decomposed"
    collider_parts: int = Field(8, ge=1, le=32)


def child_job(db: Session, ctx: AppContext, user: User, parent: Job, kind: str, params: dict, backend: str) -> Job:
    """Create a job that works on the result of another job."""
    refuse_if_stopped(db, ctx)
    check_limits(db, user, ctx, 0.0, 0)
    busy = db.scalar(select(Job.id).where(Job.parent_job_id == parent.id, Job.kind == kind, Job.status.in_(("queued", "running"))))
    if busy:
        raise HTTPException(409, f"A {kind} job for this model is already running.")
    job = Job(id=new_id(), user_id=user.id, kind=kind, parent_job_id=parent.id, input_type=parent.input_type,
              prompt=parent.prompt, backend=backend, seed=parent.seed, params=params, gpu_seconds_reserved=0.0)
    db.add(job)
    db.commit()
    return job


def require_model(db: Session, parent: Job) -> None:
    has_glb = db.scalar(select(Asset.id).where(Asset.job_id == parent.id, Asset.kind == "glb"))
    if parent.kind not in ("mesh", "text3d") or parent.status != "succeeded" or not has_glb:
        raise HTTPException(409, "This only works on a finished 3D model.")


@router.post("/jobs/{job_id}/finish", status_code=201)
def start_finishing(job_id: str, body: FinishOptions = Body(default_factory=FinishOptions), user: User = Depends(current_user),
                    ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    """Clean the mesh, make LODs and colliders, paint the source pixels on, and map confidence."""
    parent = own_job(db, user, job_id)
    require_model(db, parent)
    if not blender.available(ctx.settings):
        raise HTTPException(503, "Finishing is not set up on this server.")
    job = child_job(db, ctx, user, parent, "finish", body.model_dump(), "finishing")
    return job_view(job, db)
