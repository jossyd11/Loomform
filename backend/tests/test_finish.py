"""Finishing, with a real headless Blender and the CPU fake GPU worker."""
import io
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from blender_env import blender_cmd
from conftest import make_client
from gpu_worker.app import create_app as create_worker
from gpu_worker.runners.fake import FakeRunner
from loomform.backends.remote import RemoteMeshBackend
from loomform.glb import validate_glb
from loomform.gltf_io import read_glb_mesh
from loomform.jobs.worker import run_once

pytestmark = pytest.mark.skipif(blender_cmd() is None, reason="no Blender available (set LOOMFORM_TEST_BLENDER_CMD)")
TOKEN = "t" * 32


def disc_picture(size=320):
    img = Image.new("RGB", (size, size), (240, 240, 240))
    d = ImageDraw.Draw(img)
    d.ellipse([30, 30, size - 30, size - 30], fill=(210, 60, 40))
    d.ellipse([110, 90, 170, 150], fill=(30, 90, 220))  # a blue mark: front/back evidence
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


@pytest.fixture
def worker(tmp_path):
    app = create_worker(runners=FakeRunner(), token=TOKEN, data_dir=tmp_path / "gpu")
    yield app
    app.state.manager.stop()


@pytest.fixture
def parent(ctx, settings, user, worker):
    settings.gpu_worker_url, settings.gpu_worker_token, settings.gpu_poll_seconds = "http://worker", TOKEN, 0.01
    settings.blender_cmd = blender_cmd()
    ctx.backends["trellis2"] = RemoteMeshBackend(settings, client=TestClient(worker, base_url="http://worker"), sleep=lambda s: None)
    r = user.post("/api/jobs", files={"file": ("a.png", disc_picture(), "image/png")}, data={"backend": "trellis2"})
    assert r.status_code == 201
    run_once(ctx)
    j = user.get(f"/api/jobs/{r.json()['id']}").json()
    assert j["status"] == "succeeded"
    return j


def finish(ctx, user, parent, **opts):
    r = user.post(f"/api/jobs/{parent['id']}/finish", json=opts)
    assert r.status_code == 201, r.text
    run_once(ctx)
    return user.get(f"/api/jobs/{r.json()['id']}").json()


def asset(job, kind):
    return next(a for a in job["assets"] if a["kind"] == kind)


def test_finishing_makes_lods_colliders_confidence_and_a_report(ctx, user, parent):
    j = finish(ctx, user, parent, lod0_faces=1500, lod1_faces=600, lod2_faces=200)
    assert j["status"] == "succeeded", j
    kinds = {a["kind"] for a in j["assets"]}
    assert {"lod0", "lod1", "lod2", "collider", "collider_glb", "confidence", "report", "passport"} <= kinds
    faces = []
    for k in ("lod0", "lod1", "lod2"):
        glb = user.get(f"/api/assets/{asset(j, k)['id']}").content
        validate_glb(glb, 10**8)
        m = read_glb_mesh(glb)
        assert m.base_color is not None and m.uvs is not None
        faces.append(len(m.faces))
    assert faces[0] > faces[1] > faces[2] and faces[0] <= 1550 and faces[2] <= 260
    rep = user.get(f"/api/assets/{asset(j, 'report')['id']}").json()
    assert rep["game_ready"] is True and rep["gates"]["lod0_faces"]["ok"] and rep["gates"]["lod0_bytes"]["ok"]
    assert rep["lods"]["lod0"]["bytes"] < 5_000_000
    col = user.get(f"/api/assets/{asset(j, 'collider')['id']}").json()
    assert col["kind"] == "decomposed" and col["shapes"] and col["aabb"]["max"][0] > col["aabb"]["min"][0]
    cglb = user.get(f"/api/assets/{asset(j, 'collider_glb')['id']}").content
    import trimesh
    names = list(trimesh.load(io.BytesIO(cglb), file_type="glb").geometry)
    assert names and all(n.startswith("UCX_prop_") for n in names)


def test_source_pixels_are_painted_on_and_confidence_says_what_was_seen(ctx, user, parent):
    j = finish(ctx, user, parent, lod0_faces=3000, lod1_faces=800, lod2_faces=300)
    rep = user.get(f"/api/assets/{asset(j, 'report')['id']}").json()
    proj = rep["projection"]
    assert proj["applied"] is True, proj
    assert proj["camera_iou"] > 0.8
    assert 0.2 < proj["seen_fraction"] < 0.7  # a sphere seen from one side: about half
    conf = np.asarray(Image.open(io.BytesIO(user.get(f"/api/assets/{asset(j, 'confidence')['id']}").content)).convert("RGB"))
    assert (conf[..., 1] > 200).any() and (conf[..., 0] > 200).any()  # both seen (green) and guessed (red) texels exist
    # the real picture's blue mark now shows in the painted texture of LOD0
    tex = np.asarray(read_glb_mesh(user.get(f"/api/assets/{asset(j, 'lod0')['id']}").content).base_color.convert("RGB")).astype(int)
    blue = (tex[..., 2] > 150) & (tex[..., 0] < 90)
    assert blue.sum() > 30
    p = user.get(f"/api/assets/{asset(j, 'passport')['id']}").json()
    ids = {c["id"] for c in p["components"]}
    assert {"blender", "loomform-finishing"} <= ids and p["kind"] == "finish"


def test_projection_off_leaves_everything_guessed(ctx, user, parent):
    j = finish(ctx, user, parent, lod0_faces=1500, project_source=False)
    rep = user.get(f"/api/assets/{asset(j, 'report')['id']}").json()
    assert rep["projection"]["applied"] is False and "switched off" in rep["projection"]["reason"]
    conf = np.asarray(Image.open(io.BytesIO(user.get(f"/api/assets/{asset(j, 'confidence')['id']}").content)).convert("RGB"))
    assert conf[..., 1].max() == 0 and conf[..., 0].max() == 255


def test_size_gate_shrinks_the_texture_and_flags_what_it_cannot_fix(ctx, user, parent):
    j = finish(ctx, user, parent, lod0_faces=1500, max_mb=0.2)
    rep = user.get(f"/api/assets/{asset(j, 'report')['id']}").json()
    assert rep["gates"]["lod0_bytes"]["ok"] and rep["lods"]["lod0"]["bytes"] <= 200_000
    # geometry alone cannot fit 50 KB for 4000 faces: the texture is shrunk as far as it goes and the report says so
    j = finish(ctx, user, parent, lod0_faces=4000, max_mb=0.05)
    rep = user.get(f"/api/assets/{asset(j, 'report')['id']}").json()
    assert rep["lods"]["lod0"].get("over_budget") is True and rep["lods"]["lod0"]["texture_px"] <= 256
    assert rep["game_ready"] is False and any("MB" in w for w in rep["warnings"])


def test_box_collider_option(ctx, user, parent):
    j = finish(ctx, user, parent, lod0_faces=1000, collider="box")
    col = user.get(f"/api/assets/{asset(j, 'collider')['id']}").json()
    assert col["kind"] == "box" and len(col["shapes"]) == 1


def test_finish_rules(app, ctx, admin, user, parent, settings):
    from conftest import signup
    other = signup(app, admin, "other@example.com")
    assert other.post(f"/api/jobs/{parent['id']}/finish", json={}).status_code == 404
    assert user.post(f"/api/jobs/{parent['id']}/finish", json={"lod0_faces": 5}).status_code == 422
    r = user.post(f"/api/jobs/{parent['id']}/finish", json={})
    assert r.status_code == 201
    assert user.post(f"/api/jobs/{parent['id']}/finish", json={}).status_code == 409  # one at a time
    run_once(ctx)
    # finishing a finish job, or an unfinished one, is refused
    assert user.post(f"/api/jobs/{r.json()['id']}/finish", json={}).status_code == 409
    settings.blender_cmd = ""
    assert user.post(f"/api/jobs/{parent['id']}/finish", json={}).status_code == 503


def test_finish_survives_a_model_that_cannot_be_matched(ctx, user, parent, monkeypatch):
    # an unrelated silhouette (a thin bar) cannot be the camera of a sphere: projection is skipped, not faked
    from loomform.pipelines import finish as fin
    bar = np.zeros((200, 200), dtype=bool)
    bar[10:190, 95:105] = True
    monkeypatch.setattr(fin, "_source", lambda io_: (np.full((200, 200, 3), 90, dtype=np.uint8), bar))
    j = finish(ctx, user, parent, lod0_faces=1000)
    rep = user.get(f"/api/assets/{asset(j, 'report')['id']}").json()
    assert j["status"] == "succeeded" and rep["projection"]["applied"] is False
    assert "could not be matched" in rep["projection"]["reason"] and rep["warnings"]
