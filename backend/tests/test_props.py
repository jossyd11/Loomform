"""Breakable props end to end: real Blender, CPU fake GPU worker for the parent model."""
import io
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from blender_env import blender_cmd
from gpu_worker.app import create_app as create_worker
from gpu_worker.runners.fake import FakeRunner
from loomform.backends.remote import RemoteMeshBackend
from loomform.jobs.worker import run_once

pytestmark = pytest.mark.skipif(blender_cmd() is None, reason="no Blender available (set LOOMFORM_TEST_BLENDER_CMD)")
TOKEN = "t" * 32


def picture():
    img = Image.new("RGB", (256, 256), (235, 235, 235))
    ImageDraw.Draw(img).ellipse([30, 30, 226, 226], fill=(170, 120, 70))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


@pytest.fixture
def parent(ctx, settings, user):
    worker = create_worker(runners=FakeRunner(), token=TOKEN, data_dir=ctx.settings.data_dir / "gpu")
    settings.gpu_worker_url, settings.gpu_worker_token, settings.blender_cmd = "http://worker", TOKEN, blender_cmd()
    ctx.backends["trellis2"] = RemoteMeshBackend(settings, client=TestClient(worker, base_url="http://worker"), sleep=lambda s: None)
    r = user.post("/api/jobs", files={"file": ("a.png", picture(), "image/png")}, data={"backend": "trellis2"}).json()
    run_once(ctx)
    j = user.get(f"/api/jobs/{r['id']}").json()
    assert j["status"] == "succeeded"
    yield j
    worker.state.manager.stop()


def props_job(ctx, user, parent, **opts):
    r = user.post(f"/api/jobs/{parent['id']}/props", json=opts)
    assert r.status_code == 201, r.text
    run_once(ctx)
    return user.get(f"/api/jobs/{r.json()['id']}").json()


def asset(job, kind):
    return next(a for a in job["assets"] if a["kind"] == kind)


def test_a_sphere_becomes_breakable_pieces_with_mass_joints_and_colliders(ctx, user, parent):
    j = props_job(ctx, user, parent, height_m=0.5, material="wood", pieces=6)
    assert j["status"] == "succeeded", j
    props = user.get(f"/api/assets/{asset(j, 'props')['id']}").json()
    assert 4 <= len(props["parts"]) <= 6 and props["joints"] and props["units"] == "meters"
    # a wooden ball 0.5 m across: volume about (4/3) pi (0.25)^3 = 0.065 m3, mass about 39 kg at 600 kg/m3
    assert props["total_mass_kg"] == pytest.approx(0.0654 * 600, rel=0.2)
    assert all(p["collider"] and p["mass_kg"] > 0 for p in props["parts"])
    ys = [p["bbox"]["min"][1] for p in props["parts"]]
    assert min(ys) == pytest.approx(0, abs=0.01)  # the base sits on the ground
    assert all(j_["strength_n"] > 0 and j_["area_m2"] > 0 for j_ in props["joints"])
    pieces = user.get(f"/api/assets/{asset(j, 'props_glb')['id']}").content
    doc = json.loads(pieces[20:20 + int.from_bytes(pieces[12:16], "little")])
    assert len(doc["nodes"]) == len(props["parts"]) and all(len(m["primitives"]) <= 2 for m in doc["meshes"])  # surface + cut faces
    rep = user.get(f"/api/assets/{asset(j, 'report')['id']}").json()
    assert rep["breaking_wind_ms"] is not None and rep["wind_checks"][0]["verdict"] == "intact"
    p = user.get(f"/api/assets/{asset(j, 'passport')['id']}").json()
    assert p["kind"] == "props" and {"blender", "loomform-finishing"} <= {c["id"] for c in p["components"]}


def test_a_prop_breaks_apart_in_a_wind_test(ctx, user, parent):
    j = props_job(ctx, user, parent, height_m=1.0, material="wood", pieces=6, fragility="fragile")
    rep = user.get(f"/api/assets/{asset(j, 'report')['id']}").json()
    bw = rep["breaking_wind_ms"]
    assert bw is not None
    calm = user.post(f"/api/jobs/{j['id']}/wind-test", json={"wind_ms": max(bw * 0.4, 1)}).json()
    storm = user.post(f"/api/jobs/{j['id']}/wind-test", json={"wind_ms": min(bw * 2.5, 150), "duration": 6}).json()
    assert calm["verdict"] == "intact" and calm["events"] == []
    assert storm["verdict"] in ("partial", "collapsed") and storm["detached"] and storm["events"][0]["kind"] == "break"
    assert storm["max_displacement_m"] > 0.3


def test_sturdy_breaks_later_than_fragile_and_bigger_is_heavier(ctx, user, parent):
    fragile = user.get(f"/api/assets/{asset(props_job(ctx, user, parent, fragility='fragile', pieces=5), 'report')['id']}").json()
    sturdy_job = props_job(ctx, user, parent, fragility="sturdy", pieces=5)
    sturdy = user.get(f"/api/assets/{asset(sturdy_job, 'report')['id']}").json()
    assert (sturdy["breaking_wind_ms"] or 1e9) > fragile["breaking_wind_ms"]
    big = user.get(f"/api/assets/{asset(props_job(ctx, user, parent, height_m=2.0, pieces=5), 'report')['id']}").json()
    assert big["total_mass_kg"] == pytest.approx(fragile["total_mass_kg"] * 8, rel=0.1)  # twice the height is eight times the volume


def test_rooted_props_have_ground_joints_and_a_sway_rig_is_made_on_request(ctx, user, parent):
    j = props_job(ctx, user, parent, ground="rooted", rig="sway", rig_bones=4, pieces=4)
    assert j["status"] == "succeeded", j
    props = user.get(f"/api/assets/{asset(j, 'props')['id']}").json()
    assert any(x["b"] == "ground" and x["type"] == "rooted" for x in props["joints"])
    rep = user.get(f"/api/assets/{asset(j, 'report')['id']}").json()
    assert rep["rig"]["needs_review"] is True
    rig = user.get(f"/api/assets/{asset(j, 'rigged_glb')['id']}").content
    jl = int.from_bytes(rig[12:16], "little")
    doc = json.loads(rig[20:20 + jl])
    assert len(doc["skins"][0]["joints"]) == 4 and doc["animations"]


def test_rules(app, ctx, admin, user, parent, settings):
    from conftest import signup
    other = signup(app, admin, "other@example.com")
    assert other.post(f"/api/jobs/{parent['id']}/props", json={}).status_code == 404
    assert user.post(f"/api/jobs/{parent['id']}/props", json={"pieces": 1}).status_code == 422
    assert user.post(f"/api/jobs/{parent['id']}/props", json={"material": "cheese"}).status_code == 422
    assert user.post(f"/api/jobs/{parent['id']}/wind-test", json={"wind_ms": 10}).status_code == 409  # not a props job
    j = props_job(ctx, user, parent, pieces=3)
    assert other.post(f"/api/jobs/{j['id']}/wind-test", json={"wind_ms": 10}).status_code == 404
    assert user.post(f"/api/jobs/{j['id']}/wind-test", json={"wind_ms": 500}).status_code == 422
    settings.blender_cmd = ""
    assert user.post(f"/api/jobs/{parent['id']}/props", json={}).status_code == 503


def test_a_model_that_is_not_a_closed_solid_fails_clearly(ctx, user, settings):
    # the fake text-to-3D cube is closed, but a text job from the fake backend has no GLB solid problems; use an open mesh instead
    from loomform.glb import build_plain_meshes_glb, build_pbr_glb
    from loomform.models import Asset, Job
    r = user.post("/api/jobs", data={"prompt": "a crate"}).json()
    run_once(ctx)
    settings.blender_cmd = blender_cmd()
    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype="<f4")
    png = io.BytesIO()
    Image.new("RGB", (8, 8), (9, 9, 9)).save(png, format="PNG")
    open_glb = build_pbr_glb(v.tobytes(), np.tile(np.array([[0, 0, 1]], "<f4"), (4, 1)).tobytes(), np.array([[0, 0], [1, 0], [1, 1], [0, 1]], "<f4").tobytes(),
                             np.array([0, 1, 2, 0, 2, 3], "<u4").tobytes(), png.getvalue())
    with ctx.db.session() as s:
        glb = s.query(Asset).filter(Asset.job_id == r["id"], Asset.kind == "glb").one()
        ctx.storage.put(glb.storage_key, open_glb, "model/gltf-binary")
    j = props_job(ctx, user, r)
    assert j["status"] == "failed" and "closed solid" in j["error"]
