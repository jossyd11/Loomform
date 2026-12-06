import re
import shutil
from datetime import datetime, timedelta, UTC

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .. import blender
from ..context import AppContext
from ..limits import limits_for, usage_for
from ..models import AuthSession, Invite, User
from ..security import DUMMY_HASH, hash_password, new_token, sha256_hex, verify_password
from .deps import current_user, get_ctx, get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")


class Credentials(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=256)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("invalid email address")
        return v


class RegisterBody(Credentials):
    invite_code: str = Field(min_length=8, max_length=100)


def user_view(user: User, ctx: AppContext, db: Session) -> dict:
    lim, use = limits_for(user, ctx.settings), usage_for(db, user.id)
    return {
        "id": user.id, "email": user.email, "is_admin": user.is_admin,
        "limits": lim.__dict__, "usage": use.__dict__,
        "upload": {"max_bytes": ctx.settings.max_upload_bytes, "max_prompt_chars": ctx.settings.max_prompt_chars},
        "backends": list(ctx.backends), "default_backend": ctx.settings.default_backend,
        "backend_info": {k: {"accepts_text": b.accepts_text} for k, b in ctx.backends.items()},
        "features": {
            "finish": blender.available(ctx.settings), "props": blender.available(ctx.settings),
            "video": shutil.which(ctx.settings.ffmpeg_cmd) is not None,
            "concept_backends": list(ctx.concept_backends), "code_backends": list(ctx.code_backends),
            "depth_backends": list(ctx.depth_backends),
        },
    }


def _start_session(response: Response, ctx: AppContext, db: Session, user: User) -> None:
    token = new_token()
    ttl = timedelta(hours=ctx.settings.session_ttl_hours)
    db.add(AuthSession(token_hash=sha256_hex(token), user_id=user.id, expires_at=datetime.now(UTC) + ttl))
    response.set_cookie(ctx.settings.cookie_name, token, max_age=int(ttl.total_seconds()), httponly=True,
                        secure=ctx.settings.cookie_secure, samesite="lax", path="/")


@router.post("/register")
def register(body: RegisterBody, response: Response, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    if len(body.password) < 10:
        raise HTTPException(422, "Password must be at least 10 characters.")
    generic = HTTPException(400, "The invite code or email is not valid.")
    invite = db.scalar(select(Invite).where(Invite.code_hash == sha256_hex(body.invite_code.strip())))
    now = datetime.now(UTC)
    if (invite is None or invite.revoked or invite.used_by or invite.expires_at < now
            or (invite.email and invite.email != body.email)
            or db.scalar(select(User.id).where(User.email == body.email))):
        raise generic
    user = User(email=body.email, password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    claimed = db.execute(update(Invite).where(Invite.id == invite.id, Invite.used_by.is_(None))
                         .values(used_by=user.id, used_at=now))
    if claimed.rowcount != 1:  # someone used it a moment ago
        db.rollback()
        raise generic
    _start_session(response, ctx, db, user)
    db.commit()
    return user_view(user, ctx, db)


@router.post("/login")
def login(body: Credentials, request: Request, response: Response, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    header = ctx.settings.client_ip_header.strip().lower()
    ip = (request.headers.get(header, "").split(",")[0].strip() if header else "") or (request.client.host if request.client else "?")
    keys = [f"email:{body.email}", f"ip:{ip}"]
    if any(ctx.throttle.blocked(k) for k in keys):
        raise HTTPException(429, "Too many failed attempts. Try again later.")
    user = db.scalar(select(User).where(User.email == body.email))
    ok = verify_password(body.password, user.password_hash if user else DUMMY_HASH)
    if not (user and ok and user.is_active):
        for k in keys:
            ctx.throttle.fail(k)
        raise HTTPException(401, "Wrong email or password.")
    ctx.throttle.reset(keys[0])
    _start_session(response, ctx, db, user)
    db.commit()
    return user_view(user, ctx, db)


@router.post("/logout")
def logout(request: Request, response: Response, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    token = request.cookies.get(ctx.settings.cookie_name)
    if token:
        sess = db.get(AuthSession, sha256_hex(token))
        if sess:
            db.delete(sess)
            db.commit()
    response.delete_cookie(ctx.settings.cookie_name, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user), ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    return user_view(user, ctx, db)
