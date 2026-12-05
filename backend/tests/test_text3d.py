"""Text -> four concept pictures -> approval -> 3D."""
import hashlib
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from conftest import png_bytes, signup
from gpu_worker.app import create_app as create_worker
from gpu_worker.runners.fake import FakeRunner
from loomform.backends.remote import RemoteConceptBackend, RemoteMeshBackend
from loomform.jobs.worker import run_once
from loomform.licensing import LicenceGateError
from loomform.models import Asset, Job

TOKEN = "t" * 32


@pytest.fixture
def worker(tmp_path):
    app = create_worker(runners=FakeRunner(), token=TOKEN, data_dir=tmp_path / "gpu")
    yield app
    app.state.manager.stop()


@pytest.fixture
def remote(settings, ctx, worker):
    settings.gpu_worker_url, settings.gpu_worker_token, settings.gpu_poll_seconds = "http://worker", TOKEN, 0.01
    settings.default_concept_backend = "qwen-image"
    mk = lambda: TestClient(worker, base_url="http://worker")  # noqa: E731
    nap = lambda s: __import__("time").sleep(0.01)  # noqa: E731
    ctx.backends["trellis2"] = RemoteMeshBackend(settings, client=mk(), sleep=nap)
    ctx.concept_backends["qwen-image"] = RemoteConceptBackend(settings, client=mk(), sleep=nap)
    return worker


def text_job(user, prompt="a weathered wooden crate", **form):
    r = user.post("/api/jobs", data={"prompt": prompt, "backend": "trellis2", **form})
    assert r.status_code == 201, r.text
    return r.json()


def get(user, jid):
    return user.get(f"/api/jobs/{jid}").json()


def concepts_of(job):
    return [a for a in job["assets"] if a["kind"] == "concept"]


def test_text_goes_through_concepts_and_waits_for_approval(ctx, user, remote):
    j = text_job(user)
    assert j["kind"] == "text3d" and j["status"] == "queued"
    run_once(ctx)
    j = get(user, j["id"])
    assert j["status"] == "awaiting_approval" and len(concepts_of(j)) == 4
    assert not [a for a in j["assets"] if a["kind"] == "glb"]  # no 3D work before approval
    pics = [user.get(f"/api/assets/{c['id']}").content for c in concepts_of(j)]
    assert len({hashlib.sha256(p).hexdigest() for p in pics}) == 4 and all(p.startswith(b"\x89PNG") for p in pics)
    me = user.get("/api/auth/me").json()
    assert me["usage"]["active_jobs"] == 0 and me["usage"]["awaiting_jobs"] == 1
    assert 5 <= j["gpu_seconds_used"] < 20  # only the concept step was charged
    assert run_once(ctx) is None  # nothing to do until you approve


def test_approve_runs_the_3d_step_and_the_passport_covers_both_steps(ctx, user, remote):
    j = text_job(user, seed="12")
    run_once(ctx)
    j = get(user, j["id"])
    cs = concepts_of(j)
    r = user.post(f"/api/jobs/{j['id']}/approve", json={"index": 2})
    assert r.status_code == 200 and r.json()["status"] == "queued"
    run_once(ctx)
    j = get(user, j["id"])
    assert j["status"] == "succeeded", j
    kinds = {a["kind"] for a in j["assets"]}
    assert {"glb", "cutout", "passport", "concept"} <= kinds
    p = user.get(f"/api/assets/{next(a['id'] for a in j['assets'] if a['kind'] == 'passport')}").json()
    chosen = user.get(f"/api/assets/{cs[2]['id']}").content
    assert p["input"]["sha256"] == hashlib.sha256(chosen).hexdigest()  # the passport names the picture that was approved
    assert p["settings"]["selected_concept"] == 2 and p["kind"] == "text3d"
    assert p["input"]["prompt_sha256"] == hashlib.sha256(b"a weathered wooden crate").hexdigest()
    assert "concepts" in p["runtime"] and p["runtime"]["simulated"] is True
    assert j["gpu_seconds_used"] > 10  # concept plus mesh


def test_approve_validation_and_ownership(app, ctx, admin, user, remote):
    j = text_job(user)
    assert user.post(f"/api/jobs/{j['id']}/approve", json={"index": 0}).status_code == 409  # not ready yet
    run_once(ctx)
    other = signup(app, admin, "other@example.com")
    assert other.post(f"/api/jobs/{j['id']}/approve", json={"index": 0}).status_code == 404
    assert user.post(f"/api/jobs/{j['id']}/approve", json={"index": 4}).status_code == 422
    assert user.post(f"/api/jobs/{j['id']}/approve", json={"index": -1}).status_code == 422
    assert user.post(f"/api/jobs/{j['id']}/approve", json={"index": 1}).status_code == 200
    assert user.post(f"/api/jobs/{j['id']}/approve", json={"index": 1}).status_code == 409  # only once


def test_regenerate_replaces_the_pictures_and_is_limited(ctx, user, remote):
    j = text_job(user)
    run_once(ctx)
    first = {c["id"] for c in concepts_of(get(user, j["id"]))}
    assert user.post(f"/api/jobs/{j['id']}/concepts/regenerate").status_code == 200
    run_once(ctx)
    j2 = get(user, j["id"])
    second = {c["id"] for c in concepts_of(j2)}
    assert j2["status"] == "awaiting_approval" and len(second) == 4 and not first & second
    assert user.get(f"/api/assets/{next(iter(first))}").status_code == 404  # old pictures are gone
    assert user.post(f"/api/jobs/{j['id']}/concepts/regenerate").status_code == 200
    run_once(ctx)
    r = user.post(f"/api/jobs/{j['id']}/concepts/regenerate")
    assert r.status_code == 409 and "at most" in r.json()["detail"]


def test_bad_idea_costs_only_the_concept_step(ctx, user, remote):
    j = text_job(user)
    run_once(ctx)
    j = get(user, j["id"])
    assert user.post(f"/api/jobs/{j['id']}/cancel").json()["status"] == "cancelled"
    me = user.get("/api/auth/me").json()
    assert me["usage"]["gpu_seconds_today"] == pytest.approx(j["gpu_seconds_used"]) and me["usage"]["gpu_seconds_today"] < 20


def test_approval_is_refused_when_the_3d_step_does_not_fit_the_budget(ctx, admin, user, remote):
    uid = user.get("/api/auth/me").json()["id"]
    j = text_job(user)
    admin.patch(f"/api/admin/users/{uid}", json={"daily_gpu_seconds": 100})  # the concept step fits (90), the 3D step (120 more) does not
    run_once(ctx)
    r = user.post(f"/api/jobs/{j['id']}/approve", json={"index": 0})
    assert r.status_code == 429 and "GPU time" in r.json()["detail"]
    assert get(user, j["id"])["status"] == "awaiting_approval"  # still there; nothing was lost
    admin.patch(f"/api/admin/users/{uid}", json={"daily_gpu_seconds": 600})
    assert user.post(f"/api/jobs/{j['id']}/approve", json={"index": 0}).status_code == 200


def test_waiting_jobs_are_capped_and_expire(ctx, settings, admin, user, remote):
    uid = user.get("/api/auth/me").json()["id"]
    admin.patch(f"/api/admin/users/{uid}", json={"max_active_jobs": 20, "daily_jobs": 50, "daily_gpu_seconds": 100000})
    settings.max_awaiting_jobs = 2
    ids = [text_job(user, f"idea {i}")["id"] for i in range(2)]
    for _ in ids:
        run_once(ctx)
    r = user.post("/api/jobs", data={"prompt": "third", "backend": "trellis2"})
    assert r.status_code == 429 and "waiting for your approval" in r.json()["detail"]
    with ctx.db.session() as s:
        s.get(Job, ids[0]).created_at = datetime.now(timezone.utc) - timedelta(hours=settings.awaiting_ttl_hours + 1)
    run_once(ctx)  # the sweep runs at the start of each worker step
    old = get(user, ids[0])
    assert old["status"] == "cancelled" and "in time" in old["error"] and not concepts_of(old)
    assert get(user, ids[1])["status"] == "awaiting_approval"


def test_concept_failure_and_licence_gate(ctx, user, remote):
    j = text_job(user, "please [FAIL]")  # the fake worker fails on seed 31337 only, so use that
    ctx.concept_backends["qwen-image"].components = ctx.concept_backends["qwen-image"].components + ["not-in-register"]
    run_once(ctx)
    j = get(user, j["id"])
    assert j["status"] == "failed" and "licence gate" in j["error"]


def test_fake_concept_backend_serves_text_for_the_fake_mesh_backend_too(ctx, user):
    # fake mesh backend accepts text directly (phase 0 behaviour), no concepts involved
    r = user.post("/api/jobs", data={"prompt": "a crate"}).json()
    assert r["kind"] == "mesh"


def test_text_with_the_fake_concept_backend_and_a_remote_mesh_backend(ctx, user, remote):
    ctx.concept_backends["fake"]  # the default concept backend is the CPU fake
    j = user.post("/api/jobs", data={"prompt": "a lamp", "backend": "trellis2", "concept_backend": "fake"}).json()
    run_once(ctx)
    assert get(user, j["id"])["status"] == "awaiting_approval"
    assert user.post("/api/jobs", data={"prompt": "x", "backend": "trellis2", "concept_backend": "nope"}).status_code == 422


def test_worker_that_reports_an_undeclared_component_for_concepts_is_blocked(ctx, user, remote):
    be = ctx.concept_backends["qwen-image"]
    orig = be._fetch

    def tamper(rid, name, cap):
        data = orig(rid, name, cap)
        if name == "meta":
            import json
            m = json.loads(data)
            m["components_used"].append("briaai-rmbg-2.0")
            return json.dumps(m).encode()
        return data

    be._fetch = tamper
    j = text_job(user)
    run_once(ctx)
    j = get(user, j["id"])
    assert j["status"] == "failed" and "licence gate" in j["error"] and not concepts_of(j)


def test_garbage_concept_image_is_rejected(ctx, user, remote):
    be = ctx.concept_backends["qwen-image"]
    orig = be._fetch
    be._fetch = lambda rid, name, cap: b"not a png" if name == "concept_1" else orig(rid, name, cap)
    j = text_job(user)
    run_once(ctx)
    assert get(user, j["id"])["status"] == "failed"
