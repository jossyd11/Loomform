import io
import threading
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from ffmpeg_env import tools
from gpu_worker.app import create_app as create_worker
from gpu_worker.runners.fake import FakeRunner
from loomform.backends.base import RunContext
from loomform.backends.remote import RemoteDepthBackend
from loomform.jobs import queue
from loomform.jobs.worker import run_once
from loomform.models import Job

TOKEN = "t" * 32


def disc():
    img = Image.new("RGB", (240, 240), (230, 235, 240))
    ImageDraw.Draw(img).ellipse([30, 30, 210, 210], fill=(200, 70, 50))
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


@pytest.fixture
def worker(tmp_path):
    app = create_worker(runners=FakeRunner(), token=TOKEN, data_dir=tmp_path / "gpu")
    yield app
    app.state.manager.stop()


def test_remote_depth_backend_returns_a_depth_map_and_reports_its_components(settings, worker):
    settings.gpu_worker_url, settings.gpu_worker_token, settings.gpu_poll_seconds = "http://worker", TOKEN, 0.01
    be = RemoteDepthBackend(settings, client=TestClient(worker, base_url="http://worker"), sleep=lambda s: None)
    assert be.check().ok
    res = be.run("job1", disc(), RunContext(report=lambda *_: None, checkpoint=lambda: None))
    assert res.depth.shape == (240, 240) and res.depth.max() > 0.9 and res.depth[0, 0] == 0
    assert res.notes["simulated"] is True and res.gpu_seconds_used >= 5


@pytest.mark.skipif(tools() is None, reason="ffmpeg is not installed")
def test_a_picture_can_take_its_depth_from_the_depth_model(ctx, settings, user, worker):
    settings.gpu_worker_url, settings.gpu_worker_token, settings.gpu_poll_seconds, settings.ffmpeg_cmd = "http://worker", TOKEN, 0.01, tools()[0]
    ctx.depth_backends["depth-anything-v2-small"] = RemoteDepthBackend(settings, client=TestClient(worker, base_url="http://worker"), sleep=lambda s: None)
    r = user.post("/api/parallax", files={"file": ("a.png", disc(), "image/png")},
                  data={"options": '{"depth_source": "model", "seconds": 1, "fps": 24, "max_side": 240}'})
    assert r.status_code == 201
    run_once(ctx)
    j = user.get(f"/api/jobs/{r.json()['id']}").json()
    assert j["status"] == "succeeded", j
    assert j["gpu_seconds_used"] >= 5  # the depth model's time is charged
    rep = user.get(f"/api/assets/{next(a['id'] for a in j['assets'] if a['kind'] == 'report')}").json()
    assert rep["depth"]["source"] == "depth-anything-v2-small"


def test_two_workers_never_run_the_same_job(ctx, user):
    uid = user.get("/api/auth/me").json()["id"]
    # make many queued jobs directly, then let four threads race to claim them
    with ctx.db.session() as s:
        for i in range(40):
            s.add(Job(user_id=uid, input_type="text", prompt=f"p{i}", backend="fake", seed=i))
    claimed: list[str] = []
    lock = threading.Lock()

    def work(name):
        while True:
            with ctx.db.session() as s:
                job = queue.claim_next(s, name)
                jid = job.id if job else None
            if jid is None:
                return
            with lock:
                claimed.append(jid)

    threads = [threading.Thread(target=work, args=(f"w{i}",)) for i in range(4)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    counts = Counter(claimed)
    assert len(claimed) >= 40 and all(c == 1 for c in counts.values()), [k for k, c in counts.items() if c > 1]
