"""Personal access tokens, for the command line and the MCP server."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import ApiToken, User
from ..security import new_token, sha256_hex
from .deps import TOKEN_PREFIX, get_db, session_user

router = APIRouter(prefix="/api/tokens", tags=["tokens"])
MAX_TOKENS_PER_USER = 20


class TokenBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    days_valid: int = Field(90, ge=1, le=365)


@router.post("", status_code=201)
def create_token(body: TokenBody, user: User = Depends(session_user), db: Session = Depends(get_db)):
    active = db.scalar(select(func.count(ApiToken.id)).where(ApiToken.user_id == user.id, ApiToken.revoked.is_(False))) or 0
    if active >= MAX_TOKENS_PER_USER:
        raise HTTPException(429, "You have too many active tokens. Revoke some first.")
    token = TOKEN_PREFIX + new_token()
    row = ApiToken(user_id=user.id, name=body.name.strip(), token_hash=sha256_hex(token), prefix=token[:10],
                   expires_at=datetime.now(timezone.utc) + timedelta(days=body.days_valid))
    db.add(row)
    db.commit()
    return {"id": row.id, "name": row.name, "token": token, "expires_at": row.expires_at}  # shown once


@router.get("")
def list_tokens(user: User = Depends(session_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.created_at.desc())).all()
    return [{"id": r.id, "name": r.name, "prefix": r.prefix, "created_at": r.created_at, "expires_at": r.expires_at,
             "last_used_at": r.last_used_at, "revoked": r.revoked} for r in rows]


@router.delete("/{token_id}", status_code=204)
def revoke_token(token_id: str, user: User = Depends(session_user), db: Session = Depends(get_db)):
    row = db.get(ApiToken, token_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(404, "Token not found.")
    row.revoked = True
    db.commit()
