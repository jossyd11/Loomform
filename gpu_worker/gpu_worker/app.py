"""The worker's HTTP app. Run:
  GPU_WORKER_TOKEN=... GPU_WORKER_RUNNER=fake uvicorn gpu_worker.app:create_app --factory
GPU_WORKER_RUNNER is a comma list: fake | trellis2 | qwen-image | depth-anything-v2-small."""
import hmac
import io
import os
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import ValidationError

from loomform.gpu_protocol import TASK_FILES, WorkRequest

from . import __version__
from .jobs import JobManager
from .runners.base import Runner

MAX_IMAGE_BYTES = 30 * 1024 * 1024
MAX_PIXELS = 40_000_000
CONTENT_TYPES = {"glb": "model/gltf-binary", "meta": "application/json"}


def make_runners(names: str) -> dict[str, Runner]:
    """task -> runner. A later name wins for a task it also covers."""
    out: dict[str, Runner] = {}
    for name in [n.strip() for n in names.split(",") if n.strip()]:
        if name == "fake":
            from .runners.fake import FakeRunner
            r = FakeRunner()
        elif name == "trellis2":
            from .runners.trellis2 import Trellis2Runner  # imports torch lazily inside
            r = Trellis2Runner(Path(os.environ.get("GPU_WORKER_WEIGHTS", "/weights")))
        elif name == "qwen-image":
            from .runners.qwen_image import QwenImageRunner
            r = QwenImageRunner(Path(os.environ.get("GPU_WORKER_WEIGHTS", "/weights")))
        elif name == "depth-anything-v2-small":
            from .runners.depth_da2 import DepthAnythingRunner
            r = DepthAnythingRunner(Path(os.environ.get("GPU_WORKER_WEIGHTS", "/weights")))
        else:
            raise RuntimeError(f"unknown runner {name!r}")
        for t in r.tasks:
            out[t] = r
    if not out:
        raise RuntimeError("GPU_WORKER_RUNNER is empty")
    return out


def create_app(runners: dict[str, Runner] | Runner | None = None, token: str | None = None,
               data_dir: Path | None = None) -> FastAPI:
    token = token or os.environ.get("GPU_WORKER_TOKEN", "")
    if len(token) < 24:
        raise RuntimeError("GPU_WORKER_TOKEN must be set to a random string of at least 24 characters")
    if runners is None:
        runners = make_runners(os.environ.get("GPU_WORKER_RUNNER", "fake"))
    elif not isinstance(runners, dict):
        runners = {t: runners for t in runners.tasks}
    manager = JobManager(runners, data_dir or Path(os.environ.get("GPU_WORKER_DATA", "/tmp/gpu-worker")))
    app = FastAPI(title="Loomform GPU worker", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.manager = manager

    def auth(request: Request) -> None:
        got = request.headers.get("authorization", "")
        if not hmac.compare_digest(got.encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "bad token")

    def find(job_id: str):
        job = manager.get(job_id)
        if job is None:
            raise HTTPException(404, "unknown job")
        return job

    @app.get("/v1/health", dependencies=[Depends(auth)])
    def health():
        names = sorted({r.name for r in runners.values()})
        first = next(iter(runners.values()))
        return {"ok": True, "version": __version__, "tasks": sorted(runners), "runner": ",".join(names), **first.health()}

    @app.post("/v1/jobs", status_code=202, dependencies=[Depends(auth)])
    async def submit(request: str = Form(...), image: UploadFile | None = File(None)):
        try:
            req = WorkRequest.model_validate_json(request)
        except ValidationError as e:
            raise HTTPException(422, "invalid request") from e
        if req.task not in runners:
            raise HTTPException(422, f"this worker does not do {req.task!r}")
        data = None
        if req.task == "concepts":
            if not (req.prompt and req.prompt.strip()):
                raise HTTPException(422, "a prompt is required")
        else:
            if image is None:
                raise HTTPException(422, "an image is required")
            data = await image.read(MAX_IMAGE_BYTES + 1)
            if len(data) > MAX_IMAGE_BYTES or not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise HTTPException(422, "image must be a PNG up to 30 MB")
            try:
                Image.MAX_IMAGE_PIXELS = MAX_PIXELS
                with Image.open(io.BytesIO(data)) as im:
                    im.verify()
            except Exception as e:
                raise HTTPException(422, "image could not be read") from e
        try:
            job, _ = manager.submit(req, data)
        except BufferError as e:
            raise HTTPException(503, "worker queue is full") from e
        return {"id": job.id}

    @app.get("/v1/jobs/{job_id}", dependencies=[Depends(auth)])
    def status(job_id: str):
        return manager.status(find(job_id))

    @app.get("/v1/jobs/{job_id}/files/{name}", dependencies=[Depends(auth)])
    def files(job_id: str, name: str):
        job = find(job_id)
        if name not in TASK_FILES[job.req.task]:
            raise HTTPException(404, "unknown file")
        path = job.dir / name
        if job.status != "succeeded" or not path.exists():
            raise HTTPException(409, "job has no result")
        return FileResponse(path, media_type=CONTENT_TYPES.get(name, "image/png"))

    @app.post("/v1/jobs/{job_id}/cancel", dependencies=[Depends(auth)])
    def cancel(job_id: str):
        manager.cancel(find(job_id))
        return {"ok": True}

    @app.delete("/v1/jobs/{job_id}", status_code=204, dependencies=[Depends(auth)])
    def delete(job_id: str):
        manager.delete(find(job_id))

    return app
