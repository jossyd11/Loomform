from collections.abc import Iterator
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..context import AppContext
from ..models import AuthSession, User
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


def current_user(request: Request, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)) -> User:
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
