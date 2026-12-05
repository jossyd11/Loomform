import secrets

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..backends.base import JobRequest
from ..context import AppContext
from ..limits import LimitError, check_can_submit
from ..models import Asset, Job, User, new_id
from ..state import gpu_stopped
from ..storage import sha256_bytes
from ..uploads import ValidationFailed, clean_prompt, validate_image
from .deps import current_user, get_ctx, get_db

router = APIRouter(prefix="/api", tags=["jobs"])


def job_view(job: Job, db: Session) -> dict:
    assets = db.scalars(select(Asset).where(Asset.job_id == job.id, Asset.kind != "input").order_by(Asset.created_at)).all()
    return {
        "id": job.id, "status": job.status, "stage": job.stage, "progress": round(job.progress, 3),
        "input_type": job.input_type, "prompt": job.prompt, "backend": job.backend, "seed": job.seed,
        "error": job.error, "created_at": job.created_at, "finished_at": job.finished_at,
        "gpu_seconds_used": job.gpu_seconds_used,
        "assets": [{"id": a.id, "kind": a.kind, "content_type": a.content_type, "size": a.size} for a in assets],
    }


def _own_job(db: Session, user: User, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None or job.user_id != user.id:  # same answer for "missing" and "not yours"
        raise HTTPException(404, "Job not found.")
    return job


@router.post("/jobs", status_code=201)
async def create_job(
    file: UploadFile | None = File(None),
    prompt: str | None = Form(None),
    seed: int | None = Form(None),
    backend: str | None = Form(None),
    user: User = Depends(current_user),
    ctx: AppContext = Depends(get_ctx),
    db: Session = Depends(get_db),
):
    s = ctx.settings
    if gpu_stopped(db, s):
        raise HTTPException(503, "Generation is paused by the operator. Try again later.")
    has_file = file is not None and bool(file.filename or file.size)
    has_prompt = bool(prompt and prompt.strip())
    if has_file == has_prompt:
        raise HTTPException(422, "Send either an image or a text prompt, not both and not neither.")
    backend_id = backend or s.default_backend
    be = ctx.backends.get(backend_id)
    if be is None:
        raise HTTPException(422, f"Unknown backend. Choose one of: {', '.join(ctx.backends)}.")

    png = None
    text = None
    try:
        if has_file:
            raw = await file.read(s.max_upload_bytes + 1)  # never read more than the limit + 1
            png, _w, _h = validate_image(raw, s)
        else:
            text = clean_prompt(prompt, s)
    except ValidationFailed as e:
        raise HTTPException(422, str(e)) from e

    job_seed = seed if seed is not None else secrets.randbelow(2**31)
    if not 0 <= job_seed < 2**31:
        raise HTTPException(422, "Seed must be between 0 and 2147483647.")
    job = Job(id=new_id(), user_id=user.id, input_type="image" if png else "text", prompt=text, backend=backend_id, seed=job_seed)
    est = be.estimate(JobRequest(job.id, job.input_type, text, png, job_seed, {}))
    try:
        check_can_submit(db, user, s, est.gpu_seconds, len(png or b""))
    except LimitError as e:
        raise HTTPException(429, str(e)) from e
    job.gpu_seconds_reserved = est.gpu_seconds
    db.add(job)
    db.flush()
    if png:
        aid = new_id()
        key = f"{user.id}/{job.id}/{aid}.png"
        ctx.storage.put(key, png, "image/png")
        db.add(Asset(id=aid, user_id=user.id, job_id=job.id, kind="input", storage_key=key,
                     content_type="image/png", size=len(png), sha256=sha256_bytes(png)))
        job.input_asset_id = aid
    db.commit()
    return job_view(job, db)


@router.get("/jobs")
def list_jobs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    jobs = db.scalars(select(Job).where(Job.user_id == user.id).order_by(Job.created_at.desc()).limit(100)).all()
    return [job_view(j, db) for j in jobs]


@router.get("/jobs/{job_id}")
def get_job(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return job_view(_own_job(db, user, job_id), db)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    job = _own_job(db, user, job_id)
    if job.status == "queued":
        from datetime import datetime, timezone
        job.status, job.stage, job.gpu_seconds_used = "cancelled", "cancelled", 0.0
        job.finished_at = datetime.now(timezone.utc)
    elif job.status == "running":
        job.cancel_requested = True
    else:
        raise HTTPException(409, "The job has already finished.")
    db.commit()
    return job_view(job, db)


@router.delete("/jobs/{job_id}", status_code=204)
def delete_job(job_id: str, user: User = Depends(current_user), ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    job = _own_job(db, user, job_id)
    if job.status in ("queued", "running"):
        raise HTTPException(409, "Cancel the job first.")
    for a in db.scalars(select(Asset).where(Asset.job_id == job.id)).all():
        ctx.storage.delete(a.storage_key)
        db.delete(a)
    db.delete(job)
    db.commit()


@router.get("/assets/{asset_id}")
def download_asset(asset_id: str, user: User = Depends(current_user), ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    from fastapi.responses import Response
    a = db.get(Asset, asset_id)
    if a is None or a.user_id != user.id:
        raise HTTPException(404, "Asset not found.")
    ext = {"model/gltf-binary": "glb", "application/json": "json", "image/png": "png"}.get(a.content_type, "bin")
    return Response(ctx.storage.get(a.storage_key), media_type=a.content_type,
                    headers={"Content-Disposition": f'attachment; filename="loomform-{a.job_id}-{a.kind}.{ext}"',
                             "Cache-Control": "private, no-store"})
