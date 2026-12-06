import json
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from ..context import AppContext
from ..models import Job, User, new_id
from ..uploads import ValidationFailed, validate_image
from .deps import current_user, get_ctx, get_db
from .jobs import check_limits, job_view, own_job, pick_seed, refuse_if_stopped, store_input

router = APIRouter(prefix="/api", tags=["parallax"])


class ParallaxOptions(BaseModel):
    seconds: float = Field(4.0, ge=1.0, le=10.0)
    fps: Literal[24, 30] = 30
    amplitude: float = Field(0.02, ge=0.005, le=0.06)
    path: Literal["circle", "lissajous", "sway"] = "circle"
    focus: float = Field(0.35, ge=0.0, le=1.0)
    max_side: int = Field(720, ge=240, le=1080)
    depth_source: Literal["auto", "mesh", "model", "heuristic"] = "auto"


@router.post("/parallax", status_code=201)
async def create_parallax(
    file: UploadFile | None = File(None),
    parent_job_id: str | None = Form(None),
    options: str | None = Form(None),
    seed: int | None = Form(None),
    user: User = Depends(current_user),
    ctx: AppContext = Depends(get_ctx),
    db: Session = Depends(get_db),
):
    """A looping 2.5D video from a picture, or from the picture behind a finished 3D job."""
    refuse_if_stopped(db, ctx)
    s = ctx.settings
    try:
        opts = ParallaxOptions.model_validate(json.loads(options) if options else {})
    except (ValidationError, json.JSONDecodeError) as e:
        raise HTTPException(422, "The options are not valid.") from e
    has_file = file is not None and bool(file.filename or file.size)
    if has_file == bool(parent_job_id):
        raise HTTPException(422, "Send either a picture or the id of a finished 3D job, not both and not neither.")
    parent, png = None, None
    if parent_job_id:
        parent = own_job(db, user, parent_job_id)
        if parent.kind not in ("mesh", "text3d", "code") or parent.status != "succeeded" or not parent.input_asset_id:
            raise HTTPException(409, "That job has no finished picture to animate.")
        if opts.depth_source == "mesh" and parent.kind == "code":
            raise HTTPException(422, "Code jobs have no 3D model to take depth from.")
    else:
        try:
            png = validate_image(await file.read(s.max_upload_bytes + 1), s)[0]
        except ValidationFailed as e:
            raise HTTPException(422, str(e)) from e
        if opts.depth_source == "mesh":
            raise HTTPException(422, "Depth from a 3D model needs a finished 3D job to start from.")
    wants_model = opts.depth_source == "model" or (opts.depth_source == "auto" and s.default_depth_backend != "heuristic" and parent is None)
    est = 0.0
    if wants_model:
        be = next((b for k, b in ctx.depth_backends.items() if k != "heuristic"), None)
        if be is None:
            raise HTTPException(422, "No depth model is set up on this server.")
        est = be.estimate().gpu_seconds
    elif opts.depth_source == "heuristic" or (opts.depth_source == "auto" and parent is None):
        pass
    job = Job(id=new_id(), user_id=user.id, kind="parallax", parent_job_id=parent.id if parent else None, input_type="image",
              backend="parallax", seed=pick_seed(seed), params=opts.model_dump())
    check_limits(db, user, ctx, est, len(png or b""))
    job.gpu_seconds_reserved = est
    db.add(job)
    db.flush()
    if png:
        store_input(ctx, db, user, job, png)
    db.commit()
    return job_view(job, db)
