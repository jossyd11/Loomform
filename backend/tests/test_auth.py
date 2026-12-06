from conftest import invite, make_client


def test_requires_login(client):
    assert client.get("/api/jobs").status_code == 401
    assert client.get("/api/auth/me").status_code == 401


def test_csrf_header_required(app):
    from fastapi.testclient import TestClient
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"email": "a@b.co", "password": "x"})
    assert r.status_code == 403


def test_register_needs_valid_invite(app, admin):
    c = make_client(app)
    body = {"email": "x@example.com", "password": "a-long-password", "invite_code": "lf-doesnotexist"}
    assert c.post("/api/auth/register", json=body).status_code == 400


def test_invite_single_use_and_session_cookie(app, admin):
    code = invite(admin)
    c1, c2 = make_client(app), make_client(app)
    r = c1.post("/api/auth/register", json={"email": "one@example.com", "password": "a-long-password", "invite_code": code})
    assert r.status_code == 200
    assert "httponly" in r.headers["set-cookie"].lower()
    assert c1.get("/api/auth/me").json()["email"] == "one@example.com"
    r = c2.post("/api/auth/register", json={"email": "two@example.com", "password": "a-long-password", "invite_code": code})
    assert r.status_code == 400


def test_invite_bound_to_email(app, admin):
    code = invite(admin, email="only@example.com")
    c = make_client(app)
    bad = {"email": "other@example.com", "password": "a-long-password", "invite_code": code}
    assert c.post("/api/auth/register", json=bad).status_code == 400
    good = {**bad, "email": "ONLY@example.com"}
    assert c.post("/api/auth/register", json=good).status_code == 200


def test_invite_revoked(app, admin):
    r = admin.post("/api/admin/invites", json={})
    assert admin.delete(f"/api/admin/invites/{r.json()['id']}").status_code == 204
    c = make_client(app)
    body = {"email": "r@example.com", "password": "a-long-password", "invite_code": r.json()["code"]}
    assert c.post("/api/auth/register", json=body).status_code == 400


def test_short_password_rejected(app, admin):
    c = make_client(app)
    r = c.post("/api/auth/register", json={"email": "s@example.com", "password": "short", "invite_code": invite(admin)})
    assert r.status_code == 422


def test_login_logout(app, user):
    c = make_client(app)
    assert c.post("/api/auth/login", json={"email": "user@example.com", "password": "nope-nope-nope"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": "user@example.com", "password": "a-long-password"}).status_code == 200
    assert c.get("/api/auth/me").status_code == 200
    assert c.post("/api/auth/logout").status_code == 200
    assert c.get("/api/auth/me").status_code == 401


def test_login_throttle(app, user):
    c = make_client(app)
    for _ in range(5):
        c.post("/api/auth/login", json={"email": "user@example.com", "password": "wrong-wrong-wrong"})
    r = c.post("/api/auth/login", json={"email": "user@example.com", "password": "a-long-password"})
    assert r.status_code == 429


def test_non_admin_cannot_use_admin_api(user):
    assert user.get("/api/admin/users").status_code == 403
    assert user.post("/api/admin/gpu-stop", json={"stopped": True}).status_code == 403
    assert user.post("/api/admin/invites", json={}).status_code == 403


def test_deactivated_user_loses_access(app, admin, user):
    uid = user.get("/api/auth/me").json()["id"]
    assert admin.patch(f"/api/admin/users/{uid}", json={"is_active": False}).status_code == 200
    assert user.get("/api/auth/me").status_code == 401
    c = make_client(app)
    assert c.post("/api/auth/login", json={"email": "user@example.com", "password": "a-long-password"}).status_code == 401


def test_admin_cannot_deactivate_self(admin):
    uid = admin.get("/api/auth/me").json()["id"]
    assert admin.patch(f"/api/admin/users/{uid}", json={"is_active": False}).status_code == 409


def test_prod_requires_secure_cookie(tmp_path):
    import pytest
    from loomform.config import Settings
    from loomform.context import build_context
    s = Settings(env="prod", cookie_secure=False, database_url=f"sqlite:///{tmp_path}/p.db", data_dir=tmp_path, _env_file=None)
    with pytest.raises(RuntimeError, match="COOKIE_SECURE"):
        build_context(s)


def test_login_throttle_uses_the_real_visitor_address_behind_a_proxy(app, ctx, user, settings):
    settings.client_ip_header = "X-NF-Client-Connection-IP"
    attacker = {"X-NF-Client-Connection-IP": "203.0.113.9"}
    c = make_client(app)
    for _ in range(5):
        c.post("/api/auth/login", json={"email": "nobody@example.com", "password": "wrong-wrong-wrong"}, headers=attacker)
    assert c.post("/api/auth/login", json={"email": "other@example.com", "password": "x" * 12}, headers=attacker).status_code == 429
    # a different visitor behind the same proxy is not locked out
    ok = c.post("/api/auth/login", json={"email": "user@example.com", "password": "a-long-password"}, headers={"X-NF-Client-Connection-IP": "198.51.100.7"})
    assert ok.status_code == 200
