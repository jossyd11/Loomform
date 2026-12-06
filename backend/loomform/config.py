"""Settings. Every value comes from environment variables (prefix LOOMFORM_).
Nothing secret has a default that would work in production."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LOOMFORM_", env_file=".env", extra="ignore")

    env: str = "dev"  # dev | prod
    database_url: str = "sqlite:///./data/loomform.db"
    data_dir: Path = Path("./data")
    storage_backend: str = "local"  # local | s3
    s3_bucket: str = ""
    s3_endpoint_url: str = ""
    s3_region: str = "auto"
    licenses_file: Path = Path(__file__).resolve().parents[2] / "licenses.yaml"

    # sessions / cookies
    session_ttl_hours: int = 24 * 7
    cookie_secure: bool = False  # must be true in prod (checked at startup)
    cookie_name: str = "loomform_session"

    # upload validation
    max_upload_bytes: int = 10 * 1024 * 1024
    max_image_pixels: int = 25_000_000
    min_image_side: int = 64
    max_prompt_chars: int = 500

    # per-user defaults (admins can override per user)
    default_daily_jobs: int = 20
    default_daily_gpu_seconds: int = 600
    default_max_active_jobs: int = 3
    default_storage_bytes: int = 500 * 1024 * 1024

    # global stop switch: true forces stop regardless of the database flag
    gpu_stop: bool = False

    # job queue
    enabled_backends: str = "fake"  # comma separated backend ids
    default_backend: str = "fake"
    enabled_concept_backends: str = "fake"
    default_concept_backend: str = "fake"
    enabled_code_backends: str = "template"
    default_code_backend: str = "template"
    llm_url: str = ""  # an OpenAI-compatible chat completions URL. Off unless all three llm_ settings are set.
    llm_key: str = ""
    llm_model: str = ""
    enabled_depth_backends: str = "heuristic"
    default_depth_backend: str = "heuristic"
    max_awaiting_jobs: int = 5
    awaiting_ttl_hours: int = 72
    max_concept_rounds: int = 3
    embedded_worker: bool = False  # run a worker thread inside the API (dev only)
    worker_poll_seconds: float = 1.0
    stale_lock_seconds: int = 300
    max_attempts: int = 3

    # login throttle (in-process; see DECISIONS.md)
    login_max_failures: int = 5
    login_window_seconds: int = 900

    # remote GPU worker (Phase 1). The token is a secret: set it only through the environment.
    gpu_worker_url: str = ""
    gpu_worker_token: str = ""
    concept_worker_url: str = ""  # empty = use gpu_worker_url
    concept_worker_token: str = ""
    depth_worker_url: str = ""
    depth_worker_token: str = ""
    concept_estimate_seconds: float = 90.0
    concept_image_size: int = 1024
    depth_estimate_seconds: float = 15.0
    gpu_job_timeout_seconds: int = 900
    gpu_poll_seconds: float = 2.0
    gpu_max_poll_errors: int = 5
    gpu_estimate_seconds: float = 120.0  # reserved from the user's budget before the run
    gpu_usd_per_second: float = 0.00019  # only used for the estimate shown to operators
    mesh_pipeline_type: str = "1024_cascade"  # 512 | 1024 | 1024_cascade | 1536_cascade
    mesh_texture_size: int = 2048
    mesh_target_faces: int = 200_000
    max_glb_bytes: int = 150 * 1024 * 1024
    max_glb_faces: int = 2_000_000

    # finishing tools (Phase 3 and 6). Empty = that feature is off.
    blender_cmd: str = ""  # e.g. "blender --background --factory-startup --python"
    blender_timeout_seconds: int = 900
    ffmpeg_cmd: str = "ffmpeg"
    ffmpeg_vcodec: str = "libx264"

    static_dir: str = ""  # a built web app (frontend/dist) to serve from this process; empty = serve the API only

    # Behind a proxy such as Netlify every request comes from the proxy's address. Name the header that carries the real
    # visitor address (Netlify: x-nf-client-connection-ip) so the login throttle does not lump everyone together.
    # Only set it if the API cannot be reached except through that proxy, because a caller could forge the header.
    client_ip_header: str = ""

    cors_origins: str = ""  # comma separated; empty = same origin only

    def __repr__(self) -> str:  # never print the worker token in logs or tracebacks
        return "Settings(...)"

    __str__ = __repr__

    @staticmethod
    def _split(value: str) -> list[str]:
        return [b.strip() for b in value.split(",") if b.strip()]

    @property
    def backend_ids(self) -> list[str]:
        return self._split(self.enabled_backends)

    @property
    def concept_backend_ids(self) -> list[str]:
        return self._split(self.enabled_concept_backends)

    @property
    def code_backend_ids(self) -> list[str]:
        return self._split(self.enabled_code_backends)

    @property
    def depth_backend_ids(self) -> list[str]:
        return self._split(self.enabled_depth_backends)


@lru_cache
def get_settings() -> Settings:
    return Settings()
