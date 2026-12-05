from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..context import AppContext
from ..limits import limits_for, usage_for
from ..models import AuthSession, Invite, User
from ..security import new_invite_code, sha256_hex
from ..state import gpu_stopped, set_gpu_stop
from .deps import admin_user, get_ctx, get_db

router = APIRouter(prefix="/api/admin", tags=["admin"])


class InviteBody(BaseModel):
    email: str | None = Field(None, max_length=320)
    days_valid: int = Field(7, ge=1, le=60)

    @field_validator("email")
    @classmethod
    def _norm(cls, v: str | None) -> str | None:
        return v.strip().lower() if v else None


@router.post("/invites", status_code=201)
def create_invite(body: InviteBody, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    code = new_invite_code()
    inv = Invite(code_hash=sha256_hex(code), email=body.email, created_by=admin.id,
                 expires_at=datetime.now(timezone.utc) + timedelta(days=body.days_valid))
    db.add(inv)
    db.commit()
    # The code is shown once; only its hash is stored.
    return {"id": inv.id, "code": code, "email": inv.email, "expires_at": inv.expires_at}


@router.get("/invites")
def list_invites(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Invite).order_by(Invite.created_at.desc()).limit(200)).all()
    return [{"id": i.id, "email": i.email, "expires_at": i.expires_at, "used": bool(i.used_by), "revoked": i.revoked} for i in rows]


@router.delete("/invites/{invite_id}", status_code=204)
def revoke_invite(invite_id: str, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    inv = db.get(Invite, invite_id)
    if inv is None:
        raise HTTPException(404, "Invite not found.")
    inv.revoked = True
    db.commit()


class UserPatch(BaseModel):
    is_active: bool | None = None
    daily_jobs: int | None = Field(None, ge=0, le=100000)
    daily_gpu_seconds: int | None = Field(None, ge=0, le=10_000_000)
    max_active_jobs: int | None = Field(None, ge=0, le=1000)
    storage_bytes: int | None = Field(None, ge=0)


@router.get("/users")
def list_users(admin: User = Depends(admin_user), ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    out = []
    for u in db.scalars(select(User).order_by(User.created_at)).all():
        out.append({"id": u.id, "email": u.email, "is_admin": u.is_admin, "is_active": u.is_active,
                    "limits": limits_for(u, ctx.settings).__dict__, "usage": usage_for(db, u.id).__dict__})
    return out


@router.patch("/users/{user_id}")
def patch_user(user_id: str, body: UserPatch, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(404, "User not found.")
    if u.id == admin.id and body.is_active is False:
        raise HTTPException(409, "You cannot deactivate yourself.")
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(u, k, v)
    if body.is_active is False:
        db.execute(delete(AuthSession).where(AuthSession.user_id == u.id))
    db.commit()
    return {"id": u.id, "is_active": u.is_active}


class StopBody(BaseModel):
    stopped: bool


@router.get("/gpu-stop")
def get_gpu_stop(_: User = Depends(admin_user), ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    return {"stopped": gpu_stopped(db, ctx.settings), "forced_by_environment": ctx.settings.gpu_stop}


@router.post("/gpu-stop")
def post_gpu_stop(body: StopBody, admin: User = Depends(admin_user), ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    set_gpu_stop(db, body.stopped, admin.id)
    db.commit()
    return {"stopped": gpu_stopped(db, ctx.settings), "forced_by_environment": ctx.settings.gpu_stop}


@router.get("/backends")
def backend_status(_: User = Depends(admin_user), ctx: AppContext = Depends(get_ctx)):
    out = []
    for b in ctx.backends.values():
        st = b.check()
        out.append({"id": b.id, "version": b.version, "ok": st.ok, "detail": st.detail, "components": b.components})
    return out
