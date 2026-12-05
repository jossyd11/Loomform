"""RemoteMeshBackend against the reference worker running its CPU fake runner (no GPU)."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import png_bytes
from gpu_worker.app import create_app as create_worker
from gpu_worker.runners.fake import FAIL_SEED, SLOW_SEED, FakeRunner
from loomform.backends.remote import RemoteMeshBackend
from loomform.glb import validate_glb
from loomform.jobs.worker import run_once
from loomform.licensing import LicenceGateError
from loomform.models import Asset, Job

TOKEN = "t" * 32


@pytest.fixture
def worker(tmp_path):
    runner = FakeRunner()
    app = create_worker(runners=runner, token=TOKEN, data_dir=tmp_path / "gpu")
    yield app
    app.state.manager.stop()


def remote(settings, worker_app, **overrides):
    settings.gpu_worker_url, settings.gpu_worker_token = "http://worker", TOKEN
    settings.gpu_poll_seconds = 0.01
    for k, v in overrides.items():
        setattr(settings, k, v)
    client = TestClient(worker_app, base_url="http://worker")
    return RemoteMeshBackend(settings, client=client, sleep=lambda s: __import__("time").sleep(0.01)), client


@pytest.fixture
def be(settings, ctx, worker):
    backend, client = remote(settings, worker)
    ctx.backends["trellis2"] = backend
    return backend


def submit(user, seed=None, backend="trellis2", data=None):
    form = {"backend": backend}
    if seed is not None:
        form["seed"] = str(seed)
    return user.post("/api/jobs", files={"file": ("a.png", data or png_bytes((128, 128), (200, 30, 30, 255)), "image/png")}, data=form)


def finish(ctx, user, job_id, tries=3):
    for _ in range(tries):
        run_once(ctx)
        j = user.get(f"/api/jobs/{job_id}").json()
        if j["status"] not in ("queued", "running"):
            return j
    return j


# ---------- happy path ----------

def test_image_job_through_remote_worker(ctx, user, be):
    j = submit(user, seed=11).json()
    assert j["backend"] == "trellis2"
    j = finish(ctx, user, j["id"])
    assert j["status"] == "succeeded", j
    kinds = {a["kind"] for a in j["assets"]}
    assert kinds == {"glb", "cutout", "passport"}
    glb = user.get(f"/api/assets/{next(a['id'] for a in j['assets'] if a['kind'] == 'glb')}").content
    stats = validate_glb(glb, 10**8)
    assert stats["faces"] > 1000 and stats["textures"] == 2
    cut = user.get(f"/api/assets/{next(a['id'] for a in j['assets'] if a['kind'] == 'cutout')}")
    assert cut.headers["content-type"] == "image/png" and cut.content.startswith(b"\x89PNG")


def test_passport_records_runtime_and_only_components_used(ctx, user, be):
    j = finish(ctx, user, submit(user, seed=5).json()["id"])
    pid = next(a["id"] for a in j["assets"] if a["kind"] == "passport")
    p = user.get(f"/api/assets/{pid}").json()
    assert p["backend"]["id"] == "trellis2" and p["seed"] == 5
    assert p["runtime"]["simulated"] is True and p["runtime"]["runner"] == "fake"
    assert [c["id"] for c in p["components"]] == ["loomform-gpu-worker"]  # fake worker used no models
    assert p["settings"]["exporter"].startswith("loomform-uvbake")


def test_gpu_seconds_are_charged_from_the_worker_report(ctx, user, be):
    j = finish(ctx, user, submit(user).json()["id"])
    assert j["gpu_seconds_used"] >= 5.0
    assert user.get("/api/auth/me").json()["usage"]["gpu_seconds_today"] == pytest.approx(j["gpu_seconds_used"])


def test_estimate_reserved_before_run(ctx, user, be, admin):
    uid = user.get("/api/auth/me").json()["id"]
    admin.patch(f"/api/admin/users/{uid}", json={"daily_gpu_seconds": 100})
    r = submit(user)  # estimate is 120 s by default
    assert r.status_code == 429 and "GPU time" in r.json()["detail"]


# ---------- failures and cancel ----------

def test_worker_failure_is_reported_without_details(ctx, user, be):
    j = finish(ctx, user, submit(user, seed=FAIL_SEED).json()["id"])
    assert j["status"] == "failed" and "RuntimeError" not in (j["error"] or "")


def test_cancel_running_job_cancels_the_remote_job(ctx, user, be, worker):
    be.sleep = lambda s: __import__("time").sleep(0.02)
    worker.state.manager.runners["mesh"].slow_seconds = 5.0
    j = submit(user, seed=SLOW_SEED).json()
    orig = be._wait

    def cancel_then_wait(rid, c, started):
        assert user.post(f"/api/jobs/{j['id']}/cancel").status_code == 200
        return orig(rid, c, started)

    be._wait = cancel_then_wait
    run_once(ctx)
    assert user.get(f"/api/jobs/{j['id']}").json()["status"] == "cancelled"
    m = worker.state.manager
    assert all(x.status in ("cancelled", "queued") or x.cancel.is_set() for x in m.jobs.values())


def test_timeout_cancels_remote_and_fails(ctx, user, settings, worker):
    backend, _ = remote(settings, worker, gpu_job_timeout_seconds=0)
    ctx.backends["trellis2"] = backend
    j = finish(ctx, user, submit(user, seed=SLOW_SEED).json()["id"], tries=1)
    assert j["status"] == "failed"


def test_gpu_stop_mid_run_cancels_remote_then_resume_starts_a_fresh_run(ctx, user, be, admin, worker):
    j = submit(user, seed=9).json()
    original = be._wait

    def stop_during_wait(rid, c, started):
        admin.post("/api/admin/gpu-stop", json={"stopped": True})
        return original(rid, c, started)

    be._wait = stop_during_wait
    run_once(ctx)
    be._wait = original
    assert user.get(f"/api/jobs/{j['id']}").json()["status"] == "queued"
    with ctx.db.session() as s:
        assert s.get(Job, j["id"]).state.get("note:remote_id:mesh") is None
    admin.post("/api/admin/gpu-stop", json={"stopped": False})
    assert finish(ctx, user, j["id"])["status"] == "succeeded"
    assert worker.state.manager.jobs == {}  # nothing left behind on the worker


def test_resume_reconnects_to_the_same_remote_job(ctx, user, be, worker):
    j = submit(user, seed=2).json()
    calls = {"submit": 0}
    original = be._submit

    def counting(req):
        calls["submit"] += 1
        return original(req)

    be._submit = counting
    # Pretend the API worker crashed after the remote job was submitted.
    with ctx.db.session() as s:
        job = s.get(Job, j["id"])
        inp = ctx.storage.get(s.scalar(select(Asset).where(Asset.job_id == j["id"], Asset.kind == "input")).storage_key)
    from loomform.backends.base import JobRequest
    rid = original(JobRequest(j["id"], "image", None, inp, 2, {}))
    with ctx.db.session() as s:
        job = s.get(Job, j["id"])
        job.state = {**job.state, "note:remote_id:mesh": rid}
    assert finish(ctx, user, j["id"])["status"] == "succeeded"
    assert calls["submit"] == 0 and len(worker.state.manager.jobs) <= 1


def test_transient_poll_errors_are_tolerated_then_give_up(ctx, user, settings, worker):
    backend, client = remote(settings, worker, gpu_max_poll_errors=3)
    ctx.backends["trellis2"] = backend
    real_get, state = client.get, {"n": 0}

    def flaky(url, **kw):
        if "/v1/jobs/" in url and "/files/" not in url:
            state["n"] += 1
            if state["n"] <= 2:
                raise httpx.ConnectError("blip")
        return real_get(url, **kw)

    client.get = flaky
    assert finish(ctx, user, submit(user).json()["id"])["status"] == "succeeded"

    def dead(url, **kw):
        if "/v1/jobs/" in url and "/files/" not in url:
            raise httpx.ConnectError("down")
        return real_get(url, **kw)

    client.get = dead
    assert finish(ctx, user, submit(user).json()["id"], tries=1)["status"] == "failed"


# ---------- never trust the worker ----------

def _run_with_tampered(ctx, user, be, worker, tamper):
    orig = be._fetch

    def fetch(rid, name, cap):
        return tamper(name, orig(rid, name, cap))

    be._fetch = fetch
    return finish(ctx, user, submit(user).json()["id"], tries=1)


def test_worker_reporting_an_undeclared_component_is_blocked(ctx, user, be, worker):
    def tamper(name, data):
        if name == "meta":
            m = json.loads(data)
            m["components_used"].append("briaai-rmbg-2.0")
            return json.dumps(m).encode()
        return data
    j = _run_with_tampered(ctx, user, be, worker, tamper)
    assert j["status"] == "failed" and "licence gate" in j["error"] and j["assets"] == []


def test_garbage_glb_from_worker_is_rejected(ctx, user, be, worker):
    j = _run_with_tampered(ctx, user, be, worker, lambda n, d: b"not a glb" * 10 if n == "glb" else d)
    assert j["status"] == "failed" and j["assets"] == []


def test_oversized_download_is_rejected(ctx, user, be, worker, settings):
    settings.max_glb_bytes = 1000
    j = finish(ctx, user, submit(user).json()["id"], tries=1)
    assert j["status"] == "failed"


def test_worker_rejects_bad_token_and_bad_input(worker):
    c = TestClient(worker)
    assert c.get("/v1/health").status_code == 401
    assert c.get("/v1/health", headers={"Authorization": "Bearer wrong"}).status_code == 401
    h = {"Authorization": f"Bearer {TOKEN}"}
    assert c.get("/v1/health", headers=h).json()["runner"] == "fake"
    req = json.dumps({"client_ref": "x", "seed": 1})
    assert c.post("/v1/jobs", headers=h, files={"image": ("a.png", b"GIF89a....", "image/png")}, data={"request": req}).status_code == 422
    assert c.post("/v1/jobs", headers=h, files={"image": ("a.png", png_bytes(), "image/png")}, data={"request": "{}"}).status_code == 422


def test_worker_submit_is_idempotent_per_client_ref(worker):
    c = TestClient(worker)
    h = {"Authorization": f"Bearer {TOKEN}"}
    req = json.dumps({"client_ref": "same", "seed": 1})
    ids = {c.post("/v1/jobs", headers=h, files={"image": ("a.png", png_bytes(), "image/png")}, data={"request": req}).json()["id"] for _ in range(3)}
    assert len(ids) == 1


def test_backend_needs_configuration(settings):
    with pytest.raises(RuntimeError, match="GPU_WORKER_URL"):
        RemoteMeshBackend(settings)
    settings.gpu_worker_url, settings.gpu_worker_token, settings.env = "http://x", TOKEN, "prod"
    with pytest.raises(RuntimeError, match="https"):
        RemoteMeshBackend(settings)


def test_check_reports_unreachable_worker(settings):
    settings.gpu_worker_url, settings.gpu_worker_token = "http://127.0.0.1:9", TOKEN
    st = RemoteMeshBackend(settings).check()
    assert st.ok is False and "unreachable" in st.detail


def test_token_never_appears_in_settings_repr(settings):
    settings.gpu_worker_token = TOKEN
    assert TOKEN not in repr(settings) and TOKEN not in str(settings)


def test_register_blocks_nvdiffrast_nvdiffrec_and_unknown_rmbg(ctx):
    for blocked in ("nvdiffrast", "nvdiffrec"):
        with pytest.raises(LicenceGateError, match="commercial"):
            ctx.register.gate([blocked])
    with pytest.raises(LicenceGateError, match="not in licenses.yaml"):
        ctx.register.gate(["briaai-rmbg-2.0"])
    with pytest.raises(LicenceGateError, match="not in licenses.yaml"):
        ctx.register.gate(["pixal3d"])  # still waiting for the owner's decision


def test_every_component_the_backend_declares_passes_the_gate(ctx):
    assert len(ctx.register.gate(RemoteMeshBackend.components)) == len(RemoteMeshBackend.components)


def test_gpu_time_is_charged_when_a_run_fails_or_is_stopped(ctx, user, be, worker):
    j = finish(ctx, user, submit(user, seed=FAIL_SEED).json()["id"])
    assert j["status"] == "failed" and j["gpu_seconds_used"] > 0  # the worker burned time before failing
    j2 = submit(user, seed=SLOW_SEED).json()
    orig = be._wait

    def cancel_then_wait(rid, c, started):
        user.post(f"/api/jobs/{j2['id']}/cancel")
        return orig(rid, c, started)

    be._wait = cancel_then_wait
    run_once(ctx)
    j2 = user.get(f"/api/jobs/{j2['id']}").json()
    assert j2["status"] == "cancelled" and j2["gpu_seconds_used"] > 0
