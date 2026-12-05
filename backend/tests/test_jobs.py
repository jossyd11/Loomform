import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from conftest import jpeg_bytes, make_client, png_bytes, signup
from loomform.backends.base import Backend, BackendStatus, Estimate, Provenance, RunResult
from loomform.glb import read_glb_json
from loomform.jobs.pipeline import run_job
from loomform.jobs.worker import run_once
from loomform.models import Asset, Job


def submit_image(c, data=None, name="a.png", **form):
    return c.post("/api/jobs", files={"file": (name, png_bytes() if data is None else data, "image/png")}, data=form)


def submit_text(c, prompt="a wooden crate", **form):
    return c.post("/api/jobs", data={"prompt": prompt, **form})


def asset_of(job, kind):
    return next(a for a in job["assets"] if a["kind"] == kind)


# ---------- end to end ----------

def test_image_job_end_to_end(ctx, user):
    r = submit_image(user, seed="7")
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "queued" and job["seed"] == 7
    assert run_once(ctx) == job["id"]
    job = user.get(f"/api/jobs/{job['id']}").json()
    assert job["status"] == "succeeded" and job["progress"] == 1.0
    assert {a["kind"] for a in job["assets"]} == {"glb", "passport"}  # input is not listed

    glb = user.get(f"/api/assets/{asset_of(job, 'glb')['id']}")
    assert glb.status_code == 200 and glb.headers["content-type"] == "model/gltf-binary"
    meta = read_glb_json(glb.content)
    assert meta["asset"]["version"] == "2.0" and meta["images"][0]["mimeType"] == "image/png"
    assert meta["asset"]["extras"]["loomform"]["passport_id"] == job["id"]

    passport = user.get(f"/api/assets/{asset_of(job, 'passport')['id']}").json()
    assert passport["schema"] == "loomform.passport/1"
    assert passport["seed"] == 7 and passport["backend"]["id"] == "fake"
    assert passport["input"]["sha256"] and "user_id" not in json.dumps(passport)
    ids = {c["id"] for c in passport["components"]}
    assert {"loomform-fake-backend", "py-pillow"} <= ids
    import hashlib
    assert passport["outputs"]["glb_sha256"] == hashlib.sha256(glb.content).hexdigest()
    assert all("region_limits" in c and "code_license" in c for c in passport["components"])


def test_text_job_and_jpeg_input(ctx, user):
    assert submit_text(user).status_code == 201
    assert user.post("/api/jobs", files={"file": ("p.jpg", jpeg_bytes(), "image/jpeg")}).status_code == 201
    assert run_once(ctx) and run_once(ctx)
    assert {j["status"] for j in user.get("/api/jobs").json()} == {"succeeded"}


def test_same_seed_same_glb(ctx, user):
    ids = []
    for _ in range(2):
        j = submit_text(user, seed="5").json()
        run_once(ctx)
        ids.append(asset_of(user.get(f"/api/jobs/{j['id']}").json(), "glb")["id"])
    a, b = (user.get(f"/api/assets/{i}").content for i in ids)
    import re
    strip = lambda x: re.sub(rb'"passport_id":"[0-9a-f]+"', b"", x)  # noqa: E731
    assert strip(a) == strip(b)


def test_failed_job_reports_generic_error(ctx, user):
    j = submit_text(user, prompt="please [FAIL] now").json()
    run_once(ctx)
    j = user.get(f"/api/jobs/{j['id']}").json()
    assert j["status"] == "failed" and "server log" in j["error"] and "requested failure" not in j["error"]


# ---------- ownership ----------

def test_users_see_only_their_own_assets(app, ctx, admin, user):
    other = signup(app, admin, "other@example.com")
    j = submit_image(user).json()
    run_once(ctx)
    j = user.get(f"/api/jobs/{j['id']}").json()
    glb_id = asset_of(j, "glb")["id"]
    assert other.get(f"/api/jobs/{j['id']}").status_code == 404
    assert other.get(f"/api/assets/{glb_id}").status_code == 404
    assert other.post(f"/api/jobs/{j['id']}/cancel").status_code == 404
    assert other.delete(f"/api/jobs/{j['id']}").status_code == 404
    assert other.get("/api/jobs").json() == []
    assert user.get(f"/api/assets/{glb_id}").status_code == 200


def test_delete_job_removes_assets(ctx, user):
    j = submit_image(user).json()
    run_once(ctx)
    j = user.get(f"/api/jobs/{j['id']}").json()
    aid = asset_of(j, "glb")["id"]
    assert user.delete(f"/api/jobs/{j['id']}").status_code == 204
    assert user.get(f"/api/assets/{aid}").status_code == 404
    with ctx.db.session() as s:
        assert s.scalar(select(Asset).where(Asset.job_id == j["id"])) is None


# ---------- upload validation ----------

@pytest.mark.parametrize("data,name", [
    (b"", "empty.png"),
    (b"just text pretending " * 50, "fake.png"),
    (b"<?php echo 1; ?>", "shell.png.php"),
    (b"\x89PNG\r\n\x1a\n" + b"garbage" * 50, "corrupt.png"),
    (b"GIF89a" + b"\x00" * 100, "a.gif"),
])
def test_rejects_bad_uploads(user, data, name):
    r = submit_image(user, data, name)
    assert r.status_code == 422, r.text


def test_rejects_too_large_and_tiny(user, settings):
    settings.max_upload_bytes = 100
    assert submit_image(user, png_bytes((256, 256))).status_code in (413, 422)
    settings.max_upload_bytes = 10_000_000
    assert submit_image(user, png_bytes((8, 8))).status_code == 422


def test_rejects_pixel_bomb(user, settings):
    settings.max_image_pixels = 10_000
    assert submit_image(user, png_bytes((200, 200))).status_code == 422


def test_rejects_animated(user):
    import io
    from PIL import Image
    frames = [Image.new("RGB", (64, 64), c) for c in ("red", "blue")]
    out = io.BytesIO()
    frames[0].save(out, format="WEBP", save_all=True, append_images=frames[1:])
    assert submit_image(user, out.getvalue(), "a.webp").status_code == 422


def test_exif_is_stripped(ctx, user):
    import io
    from PIL import Image
    img = Image.new("RGB", (100, 100), "green")
    exif = Image.Exif()
    exif[0x010E] = "SECRET-DESCRIPTION"
    out = io.BytesIO()
    img.save(out, format="JPEG", exif=exif)
    assert b"SECRET-DESCRIPTION" in out.getvalue()
    j = submit_image(user, out.getvalue(), "e.jpg").json()
    with ctx.db.session() as s:
        a = s.scalar(select(Asset).where(Asset.job_id == j["id"], Asset.kind == "input"))
        assert b"SECRET-DESCRIPTION" not in ctx.storage.get(a.storage_key)


def test_prompt_and_input_rules(user):
    assert user.post("/api/jobs").status_code == 422  # neither
    assert user.post("/api/jobs", data={"prompt": "  "}).status_code == 422
    assert user.post("/api/jobs", data={"prompt": "x" * 501}).status_code == 422
    both = user.post("/api/jobs", files={"file": ("a.png", png_bytes(), "image/png")}, data={"prompt": "x"})
    assert both.status_code == 422
    assert submit_text(user, backend="nonexistent").status_code == 422
    assert submit_text(user, seed="-1").status_code == 422


# ---------- limits ----------

def test_max_active_jobs(user):
    for _ in range(3):
        assert submit_text(user).status_code == 201
    r = submit_text(user)
    assert r.status_code == 429 and "waiting" in r.json()["detail"]


def test_daily_job_and_gpu_limits(app, ctx, admin, user):
    uid = user.get("/api/auth/me").json()["id"]
    admin.patch(f"/api/admin/users/{uid}", json={"daily_jobs": 2, "max_active_jobs": 10})
    for _ in range(2):
        assert submit_text(user).status_code == 201
    assert "Daily job limit" in submit_text(user).json()["detail"]
    admin.patch(f"/api/admin/users/{uid}", json={"daily_jobs": 50, "daily_gpu_seconds": 10})
    assert "GPU time" in submit_text(user).json()["detail"]  # 2 reserved x 5s + 5s > 10s


def test_limits_are_per_user(app, admin, user):
    other = signup(app, admin, "other@example.com")
    for _ in range(3):
        submit_text(user)
    assert submit_text(user).status_code == 429
    assert submit_text(other).status_code == 201


def test_storage_limit(app, admin, user):
    uid = user.get("/api/auth/me").json()["id"]
    admin.patch(f"/api/admin/users/{uid}", json={"storage_bytes": 100})
    r = submit_image(user)
    assert r.status_code == 429 and "Storage" in r.json()["detail"]


# ---------- global stop switch ----------

def test_gpu_stop_blocks_submission_and_workers(ctx, admin, user):
    j = submit_text(user).json()
    assert admin.post("/api/admin/gpu-stop", json={"stopped": True}).json()["stopped"] is True
    assert submit_text(user).status_code == 503
    assert run_once(ctx) is None  # worker refuses while stopped
    assert user.get(f"/api/jobs/{j['id']}").json()["status"] == "queued"
    admin.post("/api/admin/gpu-stop", json={"stopped": False})
    assert run_once(ctx) == j["id"]
    assert user.get(f"/api/jobs/{j['id']}").json()["status"] == "succeeded"


def test_gpu_stop_from_environment(ctx, admin, user, settings):
    settings.gpu_stop = True
    assert submit_text(user).status_code == 503
    assert admin.get("/api/admin/gpu-stop").json()["forced_by_environment"] is True


def test_gpu_stop_mid_job_requeues_and_resumes(ctx, admin, user):
    j = submit_text(user).json()
    backend = ctx.backends["fake"]
    original = backend.run

    def stop_midway(req, rc):
        rc.checkpoint()
        admin.post("/api/admin/gpu-stop", json={"stopped": True})
        return original(req, rc)  # first checkpoint inside raises the stop

    backend.run = stop_midway
    run_once(ctx)
    backend.run = original
    state = user.get(f"/api/jobs/{j['id']}").json()
    assert state["status"] == "queued"
    with ctx.db.session() as s:
        assert s.get(Job, j["id"]).attempts == 0
    admin.post("/api/admin/gpu-stop", json={"stopped": False})
    run_once(ctx)
    assert user.get(f"/api/jobs/{j['id']}").json()["status"] == "succeeded"


# ---------- cancel, stale, resume ----------

def test_cancel_queued_refunds_gpu_budget(ctx, user):
    j = submit_text(user).json()
    assert user.get("/api/auth/me").json()["usage"]["gpu_seconds_today"] == 5
    assert user.post(f"/api/jobs/{j['id']}/cancel").json()["status"] == "cancelled"
    assert user.get("/api/auth/me").json()["usage"]["gpu_seconds_today"] == 0
    assert run_once(ctx) is None
    assert user.post(f"/api/jobs/{j['id']}/cancel").status_code == 409


def test_cancel_running_job(ctx, user):
    j = submit_text(user).json()
    backend, original = ctx.backends["fake"], ctx.backends["fake"].run

    def cancel_first(req, rc):
        assert user.post(f"/api/jobs/{j['id']}/cancel").status_code == 200
        return original(req, rc)

    backend.run = cancel_first
    run_once(ctx)
    backend.run = original
    assert user.get(f"/api/jobs/{j['id']}").json()["status"] == "cancelled"


def test_stale_running_job_is_requeued_then_fails_after_max_attempts(ctx, user, settings):
    j = submit_text(user).json()
    with ctx.db.session() as s:
        job = s.get(Job, j["id"])
        job.status, job.attempts = "running", 1
        job.locked_at = datetime.now(timezone.utc) - timedelta(seconds=10_000)
    assert run_once(ctx) == j["id"]  # requeued, then claimed and completed
    assert user.get(f"/api/jobs/{j['id']}").json()["status"] == "succeeded"
    j2 = submit_text(user).json()
    with ctx.db.session() as s:
        job = s.get(Job, j2["id"])
        job.status, job.attempts = "running", settings.max_attempts
        job.locked_at = datetime.now(timezone.utc) - timedelta(seconds=10_000)
    run_once(ctx)
    assert user.get(f"/api/jobs/{j2['id']}").json()["status"] == "failed"


def test_finished_stages_are_not_repeated(ctx, user):
    j = submit_text(user).json()
    calls = {"n": 0}
    backend, original = ctx.backends["fake"], ctx.backends["fake"].run

    def counting(req, rc):
        calls["n"] += 1
        return original(req, rc)

    backend.run = counting
    run_once(ctx)
    with ctx.db.session() as s:  # simulate a crash right after generation
        job = s.get(Job, j["id"])
        state = dict(job.state)
        state.pop("passport_asset")
        job.state, job.status = state, "queued"
        s.query(Asset).filter(Asset.job_id == j["id"], Asset.kind == "passport").delete()
    run_once(ctx)
    assert calls["n"] == 1
    assert {a["kind"] for a in user.get(f"/api/jobs/{j['id']}").json()["assets"]} == {"glb", "passport"}


# ---------- licence gate ----------

class UnlistedBackend(Backend):
    id, version, components = "unlisted", "1", ["some-model-nobody-reviewed"]
    accepts_text = True
    def check(self): return BackendStatus(True)
    def estimate(self, req): return Estimate(1)
    def run(self, req, ctx): raise AssertionError("must never run")
    def provenance(self): return Provenance(self.id, self.version, self.components, {})


def test_licence_gate_blocks_unlisted_component(ctx, user):
    ctx.backends["unlisted"] = UnlistedBackend()
    j = submit_text(user, backend="unlisted").json()
    run_once(ctx)
    j = user.get(f"/api/jobs/{j['id']}").json()
    assert j["status"] == "failed" and "licence gate" in j["error"]
    assert j["assets"] == []


def test_licence_gate_blocks_unverified_and_noncommercial(ctx):
    reg = ctx.register
    reg.components["x-unverified"] = {"id": "x-unverified", "status": "unverified", "commercial_use": True}
    reg.components["x-nc"] = {"id": "x-nc", "status": "verified", "commercial_use": False}
    from loomform.licensing import LicenceGateError
    with pytest.raises(LicenceGateError, match="not verified"):
        reg.gate(["x-unverified"])
    with pytest.raises(LicenceGateError, match="commercial"):
        reg.gate(["x-nc"])
    assert reg.gate(["x-nc"], allow_noncommercial=True)


def test_repo_licence_register_is_complete(settings):
    from loomform.licensing import Register
    reg = Register.load(settings.licenses_file)
    assert reg.lint() == []
    assert "loomform-fake-backend" in reg.components
