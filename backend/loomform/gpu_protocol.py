"""The wire protocol between the Loomform API and a GPU worker. Any provider can host a
worker if it speaks this; `gpu_worker/` in this repo is the reference implementation.

  POST   /v1/jobs                 multipart: image (PNG, not needed for task "concepts"), request (JSON text) -> 202 {"id"}
                                  Same client_ref twice returns the same id (safe to retry).
  GET    /v1/jobs/{id}            -> JobStatus
  GET    /v1/jobs/{id}/files/{n}  n depends on the task, see TASK_FILES
  POST   /v1/jobs/{id}/cancel
  DELETE /v1/jobs/{id}            forget the job and delete its files
  GET    /v1/health               -> {"ok": true, "runner": "...", "tasks": ["mesh", ...], "version": "..."}

Every call carries `Authorization: Bearer <shared secret>`."""
from typing import Literal

from pydantic import BaseModel, Field

TASKS = ("mesh", "concepts", "depth")
# Files a finished job of each task can hand out. Nothing else is ever served.
TASK_FILES = {
    "mesh": ("glb", "cutout", "meta"),
    "concepts": ("concept_0", "concept_1", "concept_2", "concept_3", "meta"),
    "depth": ("depth", "meta"),
}
FILES = tuple(sorted({f for fs in TASK_FILES.values() for f in fs}))
TERMINAL = ("succeeded", "failed", "cancelled")


class WorkRequest(BaseModel):
    client_ref: str = Field(min_length=1, max_length=64)  # the Loomform job id (plus a stage suffix)
    task: Literal["mesh", "concepts", "depth"] = "mesh"
    seed: int = Field(ge=0, lt=2**31)
    pipeline_type: str = "1024_cascade"  # mesh
    texture_size: int = Field(2048, ge=256, le=4096)  # mesh
    target_faces: int = Field(200_000, ge=1_000, le=2_000_000)  # mesh
    prompt: str | None = Field(None, max_length=1200)  # concepts
    n_images: int = Field(4, ge=1, le=4)  # concepts
    image_size: int = Field(1024, ge=256, le=1536)  # concepts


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
    tasks: list[str] = []
