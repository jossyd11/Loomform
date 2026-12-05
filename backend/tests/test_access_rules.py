"""Every route must refuse strangers, and no signed-in user may touch another user's work."""
import pytest

from conftest import make_client, png_bytes, signup
from loomform.jobs.worker import run_once

PUBLIC = {("GET", "/api/health"), ("POST", "/api/auth/login"), ("POST", "/api/auth/register"), ("POST", "/api/auth/logout")}


def all_api_routes(app):
    """(method, path) for every API operation, read from the OpenAPI document so nothing is missed."""
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            if path.startswith("/api") and (method.upper(), path) not in PUBLIC:
                yield method.upper(), path


def test_every_api_route_needs_sign_in(app):
    anon = make_client(app)
    seen = 0
    for method, path in all_api_routes(app):
        url = path.replace("{job_id}", "x").replace("{asset_id}", "x").replace("{token_id}", "x").replace("{invite_id}", "x").replace("{user_id}", "x")
        r = anon.request(method, url)
        assert r.status_code in (401, 403), f"{method} {path} answered {r.status_code} to a stranger"
        seen += 1
    assert seen >= 25  # the loop really covered the API


def test_admin_routes_refuse_ordinary_users(app, user):
    for method, path in all_api_routes(app):
        if "/admin/" in path:
            url = path.replace("{invite_id}", "x").replace("{user_id}", "x")
            assert user.request(method, url).status_code == 403, f"{method} {path}"


@pytest.fixture
def work(ctx, user):
    j = user.post("/api/jobs", files={"file": ("a.png", png_bytes((200, 200), (200, 60, 60, 255)), "image/png")}).json()
    run_once(ctx)
    c = user.post("/api/code", data={"prompt": "a crate"}).json()
    run_once(ctx)
    return j["id"], c["id"]


def test_other_users_get_404_for_every_job_endpoint(app, admin, user, work):
    mesh, code = work
    other = signup(app, admin, "other@example.com")
    calls = [
        ("GET", f"/api/jobs/{mesh}", None), ("POST", f"/api/jobs/{mesh}/cancel", None), ("DELETE", f"/api/jobs/{mesh}", None),
        ("POST", f"/api/jobs/{mesh}/approve", {"index": 0}), ("POST", f"/api/jobs/{mesh}/concepts/regenerate", None),
        ("POST", f"/api/jobs/{mesh}/finish", {}), ("POST", f"/api/jobs/{mesh}/props", {}),
        ("POST", f"/api/jobs/{mesh}/wind-test", {"wind_ms": 10}), ("POST", f"/api/jobs/{code}/code", {"code": "x" * 30}),
        ("POST", f"/api/jobs/{code}/review", {"approved": True}),
    ]
    for method, url, body in calls:
        r = other.request(method, url, json=body) if body is not None else other.request(method, url)
        assert r.status_code == 404, f"{method} {url} -> {r.status_code}"
    assert other.post("/api/parallax", data={"parent_job_id": mesh}).status_code == 404
    mine = user.get(f"/api/jobs/{mesh}").json()
    for a in mine["assets"]:
        assert other.get(f"/api/assets/{a['id']}").status_code == 404
    assert other.get("/api/jobs").json() == []
    assert user.get(f"/api/jobs/{mesh}").status_code == 200  # and nothing of mine was changed by those calls
