from datetime import datetime, timedelta, timezone

from conftest import make_client, png_bytes
from loomform.models import ApiToken


def bearer(app, token):
    from fastapi.testclient import TestClient
    c = TestClient(app, base_url="http://testserver")  # no CSRF header, no cookie
    c.headers["Authorization"] = f"Bearer {token}"
    return c


def test_token_roundtrip_and_only_hash_stored(app, ctx, user):
    r = user.post("/api/tokens", json={"name": "mcp"})
    assert r.status_code == 201
    token = r.json()["token"]
    assert token.startswith("lf_")
    with ctx.db.session() as s:
        row = s.get(ApiToken, r.json()["id"])
        assert token not in (row.token_hash, row.prefix) and len(row.token_hash) == 64
    c = bearer(app, token)
    assert c.get("/api/auth/me").json()["email"] == "user@example.com"
    # unsafe request works without the CSRF header because a token is not a cookie
    assert c.post("/api/jobs", data={"prompt": "a crate"}).status_code == 201
    listed = user.get("/api/tokens").json()
    assert listed[0]["last_used_at"] is not None and "token" not in listed[0]


def test_bad_revoked_expired_and_deactivated_tokens_are_refused(app, ctx, admin, user):
    t = user.post("/api/tokens", json={"name": "x"}).json()
    assert bearer(app, "lf_nope").get("/api/auth/me").status_code == 401
    assert bearer(app, "notlf").get("/api/auth/me").status_code == 401
    assert user.delete(f"/api/tokens/{t['id']}").status_code == 204
    assert bearer(app, t["token"]).get("/api/auth/me").status_code == 401
    t2 = user.post("/api/tokens", json={"name": "y"}).json()
    with ctx.db.session() as s:
        s.get(ApiToken, t2["id"]).expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    assert bearer(app, t2["token"]).get("/api/auth/me").status_code == 401
    t3 = user.post("/api/tokens", json={"name": "z"}).json()
    uid = user.get("/api/auth/me").json()["id"]
    admin.patch(f"/api/admin/users/{uid}", json={"is_active": False})
    assert bearer(app, t3["token"]).get("/api/auth/me").status_code == 401


def test_a_token_cannot_create_more_tokens_and_users_cannot_touch_others(app, admin, user):
    t = user.post("/api/tokens", json={"name": "x"}).json()
    assert bearer(app, t["token"]).post("/api/tokens", json={"name": "child"}, headers={"X-Requested-With": "loomform"}).status_code == 401
    from conftest import signup
    other = signup(app, admin, "other@example.com")
    assert other.delete(f"/api/tokens/{t['id']}").status_code == 404
    assert other.get("/api/tokens").json() == []


def test_bearer_header_wins_over_cookie(app, user):
    # a valid cookie plus a bad token is refused: the token path never falls back to the cookie
    user.headers["Authorization"] = "Bearer lf_bad"
    assert user.get("/api/auth/me").status_code == 401


def test_token_limit(user):
    for i in range(20):
        assert user.post("/api/tokens", json={"name": f"t{i}"}).status_code == 201
    assert user.post("/api/tokens", json={"name": "one too many"}).status_code == 429
