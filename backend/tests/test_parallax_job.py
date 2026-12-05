"""The parallax route end to end: real renderer, real ffmpeg, CPU fake GPU worker for the mesh case."""
import io
import json
import subprocess

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from conftest import png_bytes
from ffmpeg_env import tools
from gpu_worker.app import create_app as create_worker
from gpu_worker.runners.fake import FakeRunner
from loomform.backends.remote import RemoteMeshBackend
from loomform.jobs.worker import run_once

pytestmark = pytest.mark.skipif(tools() is None, reason="ffmpeg is not installed (set LOOMFORM_TEST_FFMPEG_DIR)")
TOKEN = "t" * 32
FAST = json.dumps({"seconds": 1, "fps": 24, "max_side": 240})


def disc(size=320):
    img = Image.new("RGB", (size, size), (225, 235, 245))
    d = ImageDraw.Draw(img)
    d.ellipse([40, 40, size - 40, size - 40], fill=(200, 70, 50))
    d.ellipse([120, 100, 180, 160], fill=(30, 90, 220))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


@pytest.fixture(autouse=True)
def ffmpeg(settings):
    settings.ffmpeg_cmd = tools()[0]


def asset(job, kind):
    return next(a for a in job["assets"] if a["kind"] == kind)


def probe(data):
    import os, tempfile
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
        f.write(data)
    out = subprocess.run([tools()[1], "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                          "stream=codec_name,width,height,nb_read_frames", "-of", "json", f.name], capture_output=True, text=True, check=True).stdout
    os.unlink(f.name)
    return json.loads(out)["streams"][0]


def test_picture_to_looping_mp4(ctx, user):
    r = user.post("/api/parallax", files={"file": ("a.png", disc(), "image/png")}, data={"options": FAST})
    assert r.status_code == 201 and r.json()["kind"] == "parallax"
    run_once(ctx)
    j = user.get(f"/api/jobs/{r.json()['id']}").json()
    assert j["status"] == "succeeded", j
    assert {"video", "depth", "poster", "report", "passport"} <= {a["kind"] for a in j["assets"]}
    video = user.get(f"/api/assets/{asset(j, 'video')['id']}")
    assert video.headers["content-type"] == "video/mp4"
    s = probe(video.content)
    assert s["codec_name"] == "h264" and int(s["nb_read_frames"]) == 24 and s["width"] % 2 == 0 and max(s["width"], s["height"]) <= 240
    rep = user.get(f"/api/assets/{asset(j, 'report')['id']}").json()
    assert rep["seamless"] is True and rep["depth"]["source"] == "heuristic" and rep["frames"] == 24
    depth = np.asarray(Image.open(io.BytesIO(user.get(f"/api/assets/{asset(j, 'depth')['id']}").content)))
    assert depth.max() > 200 and depth[0, 0] == 0  # the disc is near, the corner is far


def test_depth_from_the_3d_model_of_the_same_picture(ctx, settings, user):
    worker = create_worker(runners=FakeRunner(), token=TOKEN, data_dir=ctx.settings.data_dir / "gpu")
    settings.gpu_worker_url, settings.gpu_worker_token = "http://worker", TOKEN
    ctx.backends["trellis2"] = RemoteMeshBackend(settings, client=TestClient(worker, base_url="http://worker"), sleep=lambda s: None)
    parent = user.post("/api/jobs", files={"file": ("a.png", disc(), "image/png")}, data={"backend": "trellis2"}).json()
    run_once(ctx)
    assert user.get(f"/api/jobs/{parent['id']}").json()["status"] == "succeeded"
    r = user.post("/api/parallax", data={"parent_job_id": parent["id"], "options": FAST})
    assert r.status_code == 201 and r.json()["parent_job_id"] == parent["id"]
    run_once(ctx)
    j = user.get(f"/api/jobs/{r.json()['id']}").json()
    assert j["status"] == "succeeded", j
    rep = user.get(f"/api/assets/{asset(j, 'report')['id']}").json()
    assert rep["depth"]["source"] == "mesh" and rep["depth"]["camera_iou"] > 0.8
    depth = np.asarray(Image.open(io.BytesIO(user.get(f"/api/assets/{asset(j, 'depth')['id']}").content))).astype(float) / 255
    h, w = depth.shape
    assert depth[h // 2, w // 2] > depth[h // 2, w // 8] > 0 or depth[h // 2, w // 2] > 0.8  # the sphere's middle is nearest, its rim farther
    assert depth[2, 2] == 0
    p = user.get(f"/api/assets/{asset(j, 'passport')['id']}").json()
    assert p["kind"] == "parallax" and {"ffmpeg", "loomform-finishing"} <= {c["id"] for c in p["components"]}
    worker.state.manager.stop()


def test_rules_and_validation(app, ctx, admin, user, settings):
    from conftest import signup
    pic = {"file": ("a.png", disc(), "image/png")}
    assert user.post("/api/parallax").status_code == 422  # nothing
    assert user.post("/api/parallax", files=pic, data={"parent_job_id": "x"}).status_code == 422  # both
    assert user.post("/api/parallax", files=pic, data={"options": '{"seconds": 99}'}).status_code == 422
    assert user.post("/api/parallax", files=pic, data={"options": "not json"}).status_code == 422
    assert user.post("/api/parallax", files=pic, data={"options": '{"fps": 60}'}).status_code == 422
    assert user.post("/api/parallax", files={"file": ("a.png", b"junk", "image/png")}).status_code == 422
    assert user.post("/api/parallax", files=pic, data={"options": '{"depth_source": "mesh"}'}).status_code == 422
    assert user.post("/api/parallax", files=pic, data={"options": '{"depth_source": "model"}'}).status_code == 422  # no model configured
    m = user.post("/api/jobs", data={"prompt": "a crate"}).json()
    assert user.post("/api/parallax", data={"parent_job_id": m["id"]}).status_code == 409  # not finished
    other = signup(app, admin, "other@example.com")
    assert other.post("/api/parallax", data={"parent_job_id": m["id"]}).status_code == 404


def test_flat_depth_and_missing_ffmpeg_fail_with_clear_messages(ctx, settings, user, monkeypatch):
    from loomform.backends.base import DepthResult
    monkeypatch.setattr(ctx.depth_backends["heuristic"], "run", lambda job_id, png, rc: DepthResult(np.full((50, 50), 0.5, np.float32), 1.0))
    j = user.post("/api/parallax", files={"file": ("a.png", disc(), "image/png")}, data={"options": FAST}).json()
    run_once(ctx)
    j = user.get(f"/api/jobs/{j['id']}").json()
    assert j["status"] == "failed" and "flat" in j["error"]
    monkeypatch.undo()
    settings.ffmpeg_cmd = "/nonexistent/ffmpeg"
    j = user.post("/api/parallax", files={"file": ("a.png", disc(), "image/png")}, data={"options": FAST}).json()
    run_once(ctx)
    j = user.get(f"/api/jobs/{j['id']}").json()
    assert j["status"] == "failed" and "ffmpeg" in j["error"]


def test_cancel_stops_rendering(ctx, user):
    j = user.post("/api/parallax", files={"file": ("a.png", disc(), "image/png")}, data={"options": FAST}).json()
    from loomform.pipelines import parallax as pp
    orig = pp.px.render_frames

    def cancelling(rgb, depth, params):
        user.post(f"/api/jobs/{j['id']}/cancel")
        yield from orig(rgb, depth, params)

    pp.px.render_frames = cancelling
    try:
        run_once(ctx)
    finally:
        pp.px.render_frames = orig
    assert user.get(f"/api/jobs/{j['id']}").json()["status"] == "cancelled"
