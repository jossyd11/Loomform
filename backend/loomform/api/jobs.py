import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..backends.base import ConceptRequest, JobRequest
from ..context import AppContext
from ..limits import LimitError, check_can_submit
from ..models import Asset, Job, User, new_id
from ..state import gpu_stopped
from ..storage import sha256_bytes
from ..uploads import ValidationFailed, clean_prompt, validate_image
from .deps import current_user, get_ctx, get_db

router = APIRouter(prefix="/api", tags=["jobs"])

CONTENT_EXT = {"model/gltf-binary": "glb", "application/json": "json", "image/png": "png", "video/mp4": "mp4",
               "text/javascript": "js", "text/plain": "txt"}


def job_view(job: Job, db: Session, assets: list[Asset] | None = None) -> dict:
    if assets is None:
        assets = db.scalars(select(Asset).where(Asset.job_id == job.id, Asset.kind != "input").order_by(Asset.created_at)).all()
    return {
        "id": job.id, "kind": job.kind, "parent_job_id": job.parent_job_id, "status": job.status, "stage": job.stage,
        "progress": round(job.progress, 3), "input_type": job.input_type, "prompt": job.prompt, "backend": job.backend,
        "seed": job.seed, "params": job.params, "input_asset_id": job.input_asset_id, "error": job.error, "created_at": job.created_at,
        "finished_at": job.finished_at, "gpu_seconds_used": job.gpu_seconds_used,
        "assets": [{"id": a.id, "kind": a.kind, "content_type": a.content_type, "size": a.size} for a in assets],
    }


def jobs_view(jobs: list[Job], db: Session) -> list[dict]:
    """One query for all the assets, instead of one per job."""
    if not jobs:
        return []
    rows = db.scalars(select(Asset).where(Asset.job_id.in_([j.id for j in jobs]), Asset.kind != "input")
                      .order_by(Asset.created_at)).all()
    by_job: dict[str, list[Asset]] = {}
    for a in rows:
        by_job.setdefault(a.job_id, []).append(a)
    return [job_view(j, db, by_job.get(j.id, [])) for j in jobs]


def own_job(db: Session, user: User, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None or job.user_id != user.id:  # same answer for "missing" and "not yours"
        raise HTTPException(404, "Job not found.")
    return job


def store_input(ctx: AppContext, db: Session, user: User, job: Job, png: bytes) -> None:
    aid = new_id()
    key = f"{user.id}/{job.id}/{aid}.png"
    ctx.storage.put(key, png, "image/png")
    db.add(Asset(id=aid, user_id=user.id, job_id=job.id, kind="input", storage_key=key,
                 content_type="image/png", size=len(png), sha256=sha256_bytes(png)))
    job.input_asset_id = aid


def refuse_if_stopped(db: Session, ctx: AppContext) -> None:
    if gpu_stopped(db, ctx.settings):
        raise HTTPException(503, "Generation is paused by the operator. Try again later.")


def check_limits(db: Session, user: User, ctx: AppContext, est_seconds: float, new_bytes: int, existing_job: bool = False) -> None:
    try:
        check_can_submit(db, user, ctx.settings, est_seconds, new_bytes, existing_job)
    except LimitError as e:
        raise HTTPException(429, str(e)) from e


async def read_input(file: UploadFile | None, prompt: str | None, ctx: AppContext) -> tuple[bytes | None, str | None]:
    """Exactly one of image or text. Returns (png, text)."""
    s = ctx.settings
    has_file = file is not None and bool(file.filename or file.size)
    has_prompt = bool(prompt and prompt.strip())
    if has_file == has_prompt:
        raise HTTPException(422, "Send either an image or a text prompt, not both and not neither.")
    try:
        if has_file:
            raw = await file.read(s.max_upload_bytes + 1)  # never read more than the limit + 1
            png, _w, _h = validate_image(raw, s)
            return png, None
        return None, clean_prompt(prompt, s)
    except ValidationFailed as e:
        raise HTTPException(422, str(e)) from e


def pick_seed(seed: int | None) -> int:
    job_seed = seed if seed is not None else secrets.randbelow(2**31)
    if not 0 <= job_seed < 2**31:
        raise HTTPException(422, "Seed must be between 0 and 2147483647.")
    return job_seed


@router.post("/jobs", status_code=201)
async def create_job(
    file: UploadFile | None = File(None),
    prompt: str | None = Form(None),
    seed: int | None = Form(None),
    backend: str | None = Form(None),
    concept_backend: str | None = Form(None),
    user: User = Depends(current_user),
    ctx: AppContext = Depends(get_ctx),
    db: Session = Depends(get_db),
):
    """Make a 3D mesh from an image, or from text through concept pictures you approve first."""
    refuse_if_stopped(db, ctx)
    s = ctx.settings
    backend_id = backend or s.default_backend
    be = ctx.backends.get(backend_id)
    if be is None:
        raise HTTPException(422, f"Unknown backend. Choose one of: {', '.join(ctx.backends)}.")
    png, text = await read_input(file, prompt, ctx)
    job_seed = pick_seed(seed)
    job = Job(id=new_id(), user_id=user.id, input_type="image" if png else "text", prompt=text, backend=backend_id, seed=job_seed)
    if text and not be.accepts_text:  # image-only backend: go through concept pictures
        cid = concept_backend or s.default_concept_backend
        cb = ctx.concept_backends.get(cid)
        if cb is None:
            raise HTTPException(422, f"Unknown concept backend. Choose one of: {', '.join(ctx.concept_backends)}.")
        job.kind, job.params = "text3d", {"concept_backend": cid, "round": 0}
        est = cb.estimate(ConceptRequest(job.id, text, job_seed, 4, s.concept_image_size))
    else:
        job.kind = "mesh"
        est = be.estimate(JobRequest(job.id, job.input_type, text, png, job_seed, {}))
    check_limits(db, user, ctx, est.gpu_seconds, len(png or b""))
    job.gpu_seconds_reserved = est.gpu_seconds
    db.add(job)
    db.flush()
    if png:
        store_input(ctx, db, user, job, png)
    db.commit()
    return job_view(job, db)


@router.get("/jobs")
def list_jobs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    jobs = db.scalars(select(Job).where(Job.user_id == user.id).order_by(Job.created_at.desc()).limit(100)).all()
    return jobs_view(list(jobs), db)


@router.get("/jobs/{job_id}")
def get_job(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return job_view(own_job(db, user, job_id), db)


class ApproveBody(BaseModel):
    index: int = Field(ge=0, le=3)


@router.post("/jobs/{job_id}/approve")
def approve_concept(job_id: str, body: ApproveBody, user: User = Depends(current_user), ctx: AppContext = Depends(get_ctx),
                    db: Session = Depends(get_db)):
    """Pick one of the four concept pictures. The 3D step starts, and its budget is reserved now."""
    refuse_if_stopped(db, ctx)
    job = own_job(db, user, job_id)
    if job.kind != "text3d" or job.status != "awaiting_approval":
        raise HTTPException(409, "This job is not waiting for an approval.")
    ids = (job.state or {}).get("concepts") or []
    if body.index >= len(ids):
        raise HTTPException(422, "That concept does not exist.")
    be = ctx.backends.get(job.backend)
    if be is None:
        raise HTTPException(409, "The 3D backend for this job is no longer enabled.")
    est = be.estimate(JobRequest(job.id, "image", None, b"", job.seed, {}))
    check_limits(db, user, ctx, est.gpu_seconds, 0, existing_job=True)
    job.params = {**job.params, "selected": body.index}
    job.input_asset_id = ids[body.index]
    job.gpu_seconds_reserved = job.gpu_seconds_used + est.gpu_seconds
    job.status, job.stage, job.progress = "queued", "queued", 0.0
    db.commit()
    return job_view(job, db)


@router.post("/jobs/{job_id}/concepts/regenerate")
def regenerate_concepts(job_id: str, user: User = Depends(current_user), ctx: AppContext = Depends(get_ctx),
                        db: Session = Depends(get_db)):
    """Not happy with any of the four? Ask for four new ones (a few times at most)."""
    refuse_if_stopped(db, ctx)
    job = own_job(db, user, job_id)
    if job.kind != "text3d" or job.status != "awaiting_approval":
        raise HTTPException(409, "This job is not waiting for an approval.")
    rnd = int(job.params.get("round", 0)) + 1
    if rnd >= ctx.settings.max_concept_rounds:
        raise HTTPException(409, f"You can ask for new concepts at most {ctx.settings.max_concept_rounds - 1} times. Try a different prompt.")
    cb = ctx.concept_backends.get(job.params.get("concept_backend") or ctx.settings.default_concept_backend)
    if cb is None:
        raise HTTPException(409, "The concept backend for this job is no longer enabled.")
    est = cb.estimate(ConceptRequest(job.id, job.prompt or "", job.seed, 4, ctx.settings.concept_image_size, rnd))
    check_limits(db, user, ctx, est.gpu_seconds, 0, existing_job=True)
    for a in db.scalars(select(Asset).where(Asset.job_id == job.id, Asset.kind == "concept")).all():
        ctx.storage.delete(a.storage_key)
        db.delete(a)
    state = dict(job.state or {})
    for k in ("concepts", "concept_runtime", "note:remote_id:concepts"):
        state.pop(k, None)
    job.state = state
    job.params = {**job.params, "round": rnd, "selected": None}
    job.gpu_seconds_reserved = job.gpu_seconds_used + est.gpu_seconds
    job.status, job.stage, job.progress = "queued", "queued", 0.0
    db.commit()
    return job_view(job, db)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    job = own_job(db, user, job_id)
    if job.status in ("queued", "awaiting_approval"):
        job.status, job.stage = "cancelled", "cancelled"
        job.finished_at = datetime.now(timezone.utc)
        if job.status == "queued" and not job.gpu_seconds_used:
            job.gpu_seconds_used = 0.0
    elif job.status == "running":
        job.cancel_requested = True
    else:
        raise HTTPException(409, "The job has already finished.")
    db.commit()
    return job_view(job, db)


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str, user: User = Depends(current_user), ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    job = own_job(db, user, job_id)
    if job.status in ("queued", "running"):
        raise HTTPException(409, "Cancel the job first.")
    for a in db.scalars(select(Asset).where(Asset.job_id == job.id)).all():
        ctx.storage.delete(a.storage_key)
        db.delete(a)
    db.delete(job)
    db.commit()


@router.get("/assets/{asset_id}")
def download_asset(asset_id: str, user: User = Depends(current_user), ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    a = db.get(Asset, asset_id)
    if a is None or a.user_id != user.id:
        raise HTTPException(404, "Asset not found.")
    ext = CONTENT_EXT.get(a.content_type, "bin")
    return Response(ctx.storage.get(a.storage_key), media_type=a.content_type,
                    headers={"Content-Disposition": f'attachment; filename="loomform-{(a.job_id or "x")[:8]}-{a.kind}-{a.id[:6]}.{ext}"',
                             "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
