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
    embedded_worker: bool = False  # run a worker thread inside the API (dev only)
    worker_poll_seconds: float = 1.0
    stale_lock_seconds: int = 300
    max_attempts: int = 3

    # login throttle (in-process; see DECISIONS.md)
    login_max_failures: int = 5
    login_window_seconds: int = 900

    cors_origins: str = ""  # comma separated; empty = same origin only

    @property
    def backend_ids(self) -> list[str]:
        return [b.strip() for b in self.enabled_backends.split(",") if b.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
