"""The wire protocol between the Loomform API and a GPU worker. Any provider can host a
worker if it speaks this; `gpu_worker/` in this repo is the reference implementation.

  POST   /v1/jobs                 multipart: image (PNG), request (JSON text) -> 202 {"id"}
                                  Same client_ref twice returns the same id (safe to retry).
  GET    /v1/jobs/{id}            -> JobStatus
  GET    /v1/jobs/{id}/files/{n}  n in glb | cutout | meta
  POST   /v1/jobs/{id}/cancel
  DELETE /v1/jobs/{id}            forget the job and delete its files
  GET    /v1/health               -> {"ok": true, "runner": "...", "version": "..."}

Every call carries `Authorization: Bearer <shared secret>`."""
from pydantic import BaseModel, Field

FILES = ("glb", "cutout", "meta")
TERMINAL = ("succeeded", "failed", "cancelled")


class WorkRequest(BaseModel):
    client_ref: str = Field(min_length=1, max_length=64)  # the Loomform job id
    seed: int = Field(ge=0, lt=2**31)
    pipeline_type: str = "1024_cascade"
    texture_size: int = Field(2048, ge=256, le=4096)
    target_faces: int = Field(200_000, ge=1_000, le=2_000_000)


class JobStatus(BaseModel):
    id: str
    status: str  # queued | running | succeeded | failed | cancelled
    stage: str = ""
    progress: float = 0.0
    error: str | None = None
    gpu_seconds: float | None = None


class WorkerMeta(BaseModel):
    """What the worker says it did. Loomform checks `components_used` against the licence register."""
    runner: str
    components_used: list[str]
    model_revisions: dict[str, str] = {}
    gpu_name: str | None = None
    gpu_seconds: float = 0.0
    settings: dict = {}
    stats: dict = {}
    simulated: bool = False
