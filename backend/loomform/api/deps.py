from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..context import AppContext
from ..models import ApiToken, AuthSession, User
from ..security import sha256_hex


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def get_db(ctx: AppContext = Depends(get_ctx)) -> Iterator[Session]:
    # Endpoints commit explicitly: the session is closed (and rolled back) after the
    # response may already be sent, so relying on teardown would race with the client.
    s = ctx.db.factory()
    try:
        yield s
    finally:
        s.close()


TOKEN_PREFIX = "lf_"


def _bearer_user(header: str, db: Session) -> User:
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.startswith(TOKEN_PREFIX):
        raise HTTPException(401, "Not signed in.")
    row = db.scalar(select(ApiToken).where(ApiToken.token_hash == sha256_hex(token.strip())))
    now = datetime.now(timezone.utc)
    if row is None or row.revoked or (row.expires_at and row.expires_at < now):
        raise HTTPException(401, "Not signed in.")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(401, "Not signed in.")
    if row.last_used_at is None or now - row.last_used_at > timedelta(minutes=1):
        row.last_used_at = now
        db.commit()
    return user


def session_user(request: Request, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)) -> User:
    """Cookie sessions only. Used for things a token must not be able to do (make more tokens)."""
    return _cookie_user(request, ctx, db)


def current_user(request: Request, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)) -> User:
    header = request.headers.get("authorization")
    if header:  # a token never mixes with cookies, so cross-site cookie tricks do not apply to it
        return _bearer_user(header, db)
    return _cookie_user(request, ctx, db)


def _cookie_user(request: Request, ctx: AppContext, db: Session) -> User:
    token = request.cookies.get(ctx.settings.cookie_name)
    if not token:
        raise HTTPException(401, "Not signed in.")
    sess = db.get(AuthSession, sha256_hex(token))
    if sess is None or sess.expires_at < datetime.now(timezone.utc):
        raise HTTPException(401, "Not signed in.")
    user = db.get(User, sess.user_id)
    if user is None or not user.is_active:
        raise HTTPException(401, "Not signed in.")
    return user


def admin_user(user: User = Depends(current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Administrator only.")
    return user
