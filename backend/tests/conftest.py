import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from loomform.cli import create_admin
from loomform.config import Settings
from loomform.context import build_context
from loomform.main import create_app

H = {"X-Requested-With": "loomform"}


@pytest.fixture
def settings(tmp_path):
    return Settings(env="dev", database_url=f"sqlite:///{tmp_path}/t.db", data_dir=tmp_path, _env_file=None)


@pytest.fixture
def ctx(settings):
    return build_context(settings)


@pytest.fixture
def app(settings, ctx):
    return create_app(settings, ctx)


def make_client(app) -> TestClient:
    c = TestClient(app, base_url="http://testserver")
    c.headers.update(H)
    return c


@pytest.fixture
def client(app):
    return make_client(app)


@pytest.fixture
def admin(app, ctx, monkeypatch):
    monkeypatch.setattr("loomform.cli.build_context", lambda _s: ctx)
    create_admin("admin@example.com", "correct-horse-battery")
    c = make_client(app)
    r = c.post("/api/auth/login", json={"email": "admin@example.com", "password": "correct-horse-battery"})
    assert r.status_code == 200, r.text
    return c


def invite(admin_client, **kw) -> str:
    r = admin_client.post("/api/admin/invites", json=kw)
    assert r.status_code == 201, r.text
    return r.json()["code"]


def signup(app, admin_client, email="user@example.com", password="a-long-password") -> TestClient:
    c = make_client(app)
    r = c.post("/api/auth/register", json={"email": email, "password": password, "invite_code": invite(admin_client)})
    assert r.status_code == 200, r.text
    return c


@pytest.fixture
def user(app, admin):
    return signup(app, admin)


def png_bytes(size=(128, 128), color=(200, 30, 30, 255)) -> bytes:
    out = io.BytesIO()
    Image.new("RGBA", size, color).save(out, format="PNG")
    return out.getvalue()


def jpeg_bytes(size=(128, 128)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (10, 120, 200)).save(out, format="JPEG")
    return out.getvalue()
