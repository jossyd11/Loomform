import pytest
from fastapi.testclient import TestClient

from loomform.config import Settings
from loomform.context import build_context
from loomform.main import create_app


def make(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "sandbox").mkdir()
    (dist / "index.html").write_text("<html>app</html>")
    (dist / "assets" / "a.js").write_text("console.log(1)")
    (dist / "sandbox" / "frame.html").write_text("<html>frame</html>")
    (tmp_path / "secret.txt").write_text("secret")
    s = Settings(env="dev", database_url=f"sqlite:///{tmp_path}/s.db", data_dir=tmp_path, static_dir=str(dist), _env_file=None)
    return TestClient(create_app(s, build_context(s)), base_url="http://testserver")


def test_the_web_app_is_served_with_a_safe_page_policy(tmp_path):
    c = make(tmp_path)
    r = c.get("/")
    assert r.status_code == 200 and "app" in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"] and r.headers["x-frame-options"] == "DENY"
    assert c.get("/some/page/in/the/app").text == "<html>app</html>"  # the app handles its own paths
    assert c.get("/assets/a.js").status_code == 200
    assert c.get("/api/health").json() == {"status": "ok"}
    assert c.get("/api/nope").status_code == 404 and "app" not in c.get("/api/nope").text


def test_the_code_preview_frame_gets_its_own_strict_policy(tmp_path):
    c = make(tmp_path)
    r = c.get("/sandbox/frame.html")
    csp = r.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "'unsafe-eval'" in csp and "connect-src" not in csp
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
    assert "unsafe-eval" not in c.get("/").headers["content-security-policy"]  # the main page never gets eval


def test_files_outside_the_web_folder_cannot_be_reached(tmp_path):
    c = make(tmp_path)
    for p in ("/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt", "/..%2fsecret.txt"):
        assert "secret" not in c.get(p).text


def test_a_missing_build_is_a_clear_error(tmp_path):
    s = Settings(env="dev", database_url=f"sqlite:///{tmp_path}/s.db", data_dir=tmp_path, static_dir=str(tmp_path / "nothing"), _env_file=None)
    with pytest.raises(RuntimeError, match="npm run build"):
        create_app(s, build_context(s))
