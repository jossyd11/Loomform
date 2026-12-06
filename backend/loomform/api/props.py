import json
from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import blender, windsim
from ..context import AppContext
from ..models import Asset, User
from .deps import current_user, get_ctx, get_db
from .finish import child_job, require_model
from .jobs import job_view, own_job

router = APIRouter(prefix="/api", tags=["props"])


class PropsOptions(BaseModel):
    height_m: float = Field(1.0, ge=0.02, le=100.0)
    material: Literal["wood", "stone", "glass", "metal", "plastic", "plant", "ceramic"] = "wood"
    pieces: int = Field(8, ge=2, le=24)
    fragility: Literal["sturdy", "normal", "fragile"] = "normal"
    ground: Literal["resting", "rooted", "bolted"] = "resting"
    rig: Literal["none", "sway"] = "none"
    rig_bones: int = Field(5, ge=2, le=16)


@router.post("/jobs/{job_id}/props", status_code=201)
def start_props(job_id: str, body: PropsOptions = Body(default_factory=PropsOptions), user: User = Depends(current_user),
                ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    """Split a finished model into breakable pieces with mass, break points and colliders."""
    parent = own_job(db, user, job_id)
    require_model(db, parent)
    if not blender.available(ctx.settings):
        raise HTTPException(503, "Props are not set up on this server.")
    job = child_job(db, ctx, user, parent, "props", body.model_dump(), "props")
    return job_view(job, db)


class WindBody(BaseModel):
    wind_ms: float = Field(ge=0.0, le=150.0)
    duration: float = Field(6.0, ge=1.0, le=20.0)
    gust: float = Field(0.25, ge=0.0, le=0.6)


@router.post("/jobs/{job_id}/wind-test")
def wind_test(job_id: str, body: WindBody, user: User = Depends(current_user), ctx: AppContext = Depends(get_ctx),
              db: Session = Depends(get_db)):
    """Blow a wind at a finished props job and see what comes apart. Quick enough to answer at once."""
    job = own_job(db, user, job_id)
    if job.kind != "props" or job.status != "succeeded":
        raise HTTPException(409, "The wind test needs a finished props job.")
    asset = db.scalars(select(Asset).where(Asset.job_id == job.id, Asset.kind == "props").order_by(Asset.created_at.desc())).first()
    if asset is None:
        raise HTTPException(409, "This props job has no props data.")
    props = json.loads(ctx.storage.get(asset.storage_key))
    if len(props["parts"]) > 40 or len(props["joints"]) > 400:
        raise HTTPException(409, "This prop is too large for the built-in wind test.")
    return windsim.simulate(props, body.wind_ms, body.duration, body.gust)
