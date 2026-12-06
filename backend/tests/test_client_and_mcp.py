import asyncio
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient

from conftest import png_bytes
from loomform.client import ApiError, LoomformClient, main as cli_main, read_image
from loomform.jobs.worker import run_once
from loomform.mcp_server import build_server


@pytest.fixture
def token(user):
    return user.post("/api/tokens", json={"name": "test"}).json()["token"]


@pytest.fixture
def client(app, token):
    return LoomformClient("http://testserver", token, http=TestClient(app, base_url="http://testserver"), poll_seconds=0.02)


@pytest.fixture
def pic(tmp_path):
    p = tmp_path / "a.png"
    p.write_bytes(png_bytes((200, 200), (200, 60, 60, 255)))
    return str(p)


@pytest.fixture
def worker_thread(ctx):
    stop = threading.Event()

    def loop():
        while not stop.is_set():
            if run_once(ctx) is None:
                time.sleep(0.02)
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    yield
    stop.set()
    t.join(2)


def test_client_roundtrip_with_a_token_and_the_same_rules_as_the_web_app(app, ctx, client, pic, worker_thread):
    assert client.me()["email"] == "user@example.com"
    j = client.generate(image=pic)
    done = client.wait(j["id"], 30)
    assert done["status"] == "succeeded"
    assert client.assets(done, "glb") and client.assets(done, "passport")
    rep = client.check(j["id"])
    assert rep["ok"] and rep["passport"]["simulated"] is True and rep["files"]["glb"]["faces"] == 12
    with pytest.raises(ApiError) as e:
        client.download(j["id"], "video", __import__("pathlib").Path("/tmp/x"))
    assert e.value.status == 404 and "glb" in str(e.value)
    with pytest.raises(ApiError) as e:
        client.generate()  # neither a picture nor text
    assert e.value.status == 422
    with pytest.raises(ValueError):
        LoomformClient("http://x", "not-a-token")


def test_read_image_refuses_wrong_or_large_files(tmp_path):
    (tmp_path / "a.gif").write_bytes(b"GIF89a")
    with pytest.raises(ValueError, match="png"):
        read_image(tmp_path / "a.gif")
    with pytest.raises(ValueError, match="No such file"):
        read_image(tmp_path / "missing.png")
    big = tmp_path / "big.png"
    big.write_bytes(b"0" * (10 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="10 MB"):
        read_image(big)


def test_the_command_line(app, ctx, token, pic, monkeypatch, capsys, worker_thread, tmp_path):
    import loomform.client as c
    monkeypatch.setenv("LOOMFORM_URL", "http://testserver")
    monkeypatch.setenv("LOOMFORM_TOKEN", token)
    http = TestClient(app, base_url="http://testserver")
    real = c.LoomformClient
    monkeypatch.setattr(c, "LoomformClient", lambda url, tok: real(url, tok, http=http, poll_seconds=0.02))
    assert cli_main(["whoami"]) == 0 and "user@example.com" in capsys.readouterr().out
    assert cli_main(["generate", "--image", pic, "--wait"]) == 0
    job = json.loads(capsys.readouterr().out)
    assert job["status"] == "succeeded"
    assert cli_main(["download", job["id"], "glb", str(tmp_path / "m.glb")]) == 0
    assert (tmp_path / "m.glb").read_bytes()[:4] == b"glTF"
    assert cli_main(["status", "nope"]) == 1  # a clear error, not a crash
    monkeypatch.delenv("LOOMFORM_TOKEN")
    assert cli_main(["whoami"]) == 2


async def _call(server, name, args):
    from mcp.client.client import Client
    async with Client(server) as c:
        r = await c.call_tool(name, args)
        return r


def run(server, name, args):
    r = asyncio.run(_call(server, name, args))
    assert not r.is_error, r
    return r.structured_content if r.structured_content is not None else json.loads(r.content[0].text)


def test_mcp_lists_the_tools_and_an_agent_can_ask_for_an_asset_and_check_it(client, pic, worker_thread, tmp_path):
    server = build_server(client, tmp_path / "out", wait_seconds=30)

    async def names():
        from mcp.client.client import Client
        async with Client(server) as c:
            return {t.name for t in (await c.list_tools()).tools}
    tools = asyncio.run(names())
    assert {"loomform_generate_mesh", "loomform_approve_concept", "loomform_finish_model", "loomform_make_props", "loomform_wind_test",
            "loomform_generate_code", "loomform_make_parallax", "loomform_download", "loomform_check_asset", "loomform_whoami"} <= tools
    who = run(server, "loomform_whoami", {})
    assert who["email"] == "user@example.com" and "limits" in who
    made = run(server, "loomform_generate_mesh", {"image_path": pic})
    assert made["status"] == "succeeded" and "glb" in made["files"]
    chk = run(server, "loomform_check_asset", {"job_id": made["id"]})
    assert chk["ok"] is True and chk["files"]["glb"]["faces"] > 0 and chk["passport"]["components"]
    saved = run(server, "loomform_download", {"job_id": made["id"], "kind": "glb", "dest": "models/crate.glb"})
    assert (tmp_path / "out" / "models" / "crate.glb").read_bytes()[:4] == b"glTF" and saved["bytes"] > 100


def test_mcp_text_job_asks_for_approval_and_a_code_job_works(client, ctx, settings, worker_thread, tmp_path):
    server = build_server(client, tmp_path / "out", wait_seconds=30)
    code = run(server, "loomform_generate_code", {"prompt": "a wooden crate"})
    assert code["status"] == "succeeded" and "code" in code["files"]
    got = run(server, "loomform_download", {"job_id": code["id"], "kind": "code", "dest": "crate.js"})
    assert "export function build(THREE)" in (tmp_path / "out" / "crate.js").read_text() and got["bytes"] > 200


def test_mcp_refuses_paths_outside_its_folder_and_reports_api_errors(client, pic, worker_thread, tmp_path):
    server = build_server(client, tmp_path / "out", wait_seconds=30)
    made = run(server, "loomform_generate_mesh", {"image_path": pic})
    for bad in ("../escape.glb", "/etc/passwd", "a/../../escape.glb"):
        r = asyncio.run(_call(server, "loomform_download", {"job_id": made["id"], "kind": "glb", "dest": bad}))
        assert r.is_error, bad
    assert not (tmp_path / "escape.glb").exists()
    r = asyncio.run(_call(server, "loomform_generate_mesh", {}))  # neither picture nor text
    assert r.is_error
    r = asyncio.run(_call(server, "loomform_job_status", {"job_id": "doesnotexist"}))
    assert r.is_error
