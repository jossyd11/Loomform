from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..codegen import analysis, gates
from ..context import AppContext
from ..models import Asset, Job, User, new_id
from ..storage import sha256_bytes
from ..uploads import ValidationFailed, clean_prompt, validate_image
from .deps import current_user, get_ctx, get_db
from .jobs import check_limits, job_view, own_job, pick_seed, refuse_if_stopped, store_input

router = APIRouter(prefix="/api", tags=["code"])


@router.post("/code", status_code=201)
async def create_code_job(
    file: UploadFile | None = File(None),
    prompt: str | None = Form(None),
    seed: int | None = Form(None),
    code_backend: str | None = Form(None),
    user: User = Depends(current_user),
    ctx: AppContext = Depends(get_ctx),
    db: Session = Depends(get_db),
):
    """Make a small, editable Three.js model from a picture, a sentence, or both."""
    refuse_if_stopped(db, ctx)
    s = ctx.settings
    has_file = file is not None and bool(file.filename or file.size)
    has_prompt = bool(prompt and prompt.strip())
    if not has_file and not has_prompt:
        raise HTTPException(422, "Send a picture, a sentence, or both.")
    bid = code_backend or s.default_code_backend
    be = ctx.code_backends.get(bid)
    if be is None:
        raise HTTPException(422, f"Unknown code backend. Choose one of: {', '.join(ctx.code_backends)}.")
    try:
        png = validate_image(await file.read(s.max_upload_bytes + 1), s)[0] if has_file else None
        text = clean_prompt(prompt, s) if has_prompt else None
    except ValidationFailed as e:
        raise HTTPException(422, str(e)) from e
    job = Job(id=new_id(), user_id=user.id, kind="code", input_type="image" if png else "text", prompt=text, backend=bid,
              seed=pick_seed(seed))
    check_limits(db, user, ctx, 0.0, len(png or b""))
    db.add(job)
    db.flush()
    if png:
        store_input(ctx, db, user, job, png)
    db.commit()
    return job_view(job, db)


@router.post("/suggest-route")
async def suggest_route(file: UploadFile = File(...), user: User = Depends(current_user), ctx: AppContext = Depends(get_ctx)):
    """A hint about whether a picture suits the mesh route or the code route. Nothing is stored."""
    try:
        png, _, _ = validate_image(await file.read(ctx.settings.max_upload_bytes + 1), ctx.settings)
        return analysis.suggest_route(png)
    except (ValidationFailed, ValueError) as e:
        raise HTTPException(422, str(e)) from e


class CodeBody(BaseModel):
    code: str = Field(min_length=10, max_length=40_000)


@router.post("/jobs/{job_id}/code", status_code=201)
def save_revision(job_id: str, body: CodeBody, user: User = Depends(current_user), ctx: AppContext = Depends(get_ctx),
                  db: Session = Depends(get_db)):
    """Save your edited code as a new revision, if it passes the checker."""
    job = own_job(db, user, job_id)
    if job.kind != "code" or job.status != "succeeded":
        raise HTTPException(409, "Only a finished code job can be edited.")
    res = gates.check(body.code)
    if not res.ok:
        raise HTTPException(422, {"message": "The code did not pass the checker.", "errors": res.errors})
    count = len(db.scalars(select(Asset.id).where(Asset.job_id == job.id, Asset.kind == "code")).all())
    if count >= 30:
        raise HTTPException(409, "This job already has 30 revisions. Delete the job or start a new one.")
    data = body.code.encode()
    aid = new_id()
    key = f"{user.id}/{job.id}/{aid}.js"
    ctx.storage.put(key, data, "text/javascript")
    db.add(Asset(id=aid, user_id=user.id, job_id=job.id, kind="code", storage_key=key, content_type="text/javascript",
                 size=len(data), sha256=sha256_bytes(data)))
    job.params = {**job.params, "review": None, "revision": count + 1}  # an edited model must be reviewed again
    db.commit()
    return {"asset_id": aid, "revision": count + 1, "stats": res.stats}


class ReviewBody(BaseModel):
    approved: bool
    notes: str = Field("", max_length=500)


@router.post("/jobs/{job_id}/review")
def review(job_id: str, body: ReviewBody, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Record the outcome of the side-by-side review of a code model against the source picture."""
    job = own_job(db, user, job_id)
    if job.kind != "code" or job.status != "succeeded":
        raise HTTPException(409, "Only a finished code job can be reviewed.")
    job.params = {**job.params, "review": {"approved": body.approved, "notes": body.notes.strip(),
                                           "at": datetime.now(timezone.utc).isoformat()}}
    db.commit()
    return job_view(job, db)
