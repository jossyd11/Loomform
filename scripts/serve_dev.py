"""Run the whole product on this machine for a look around: API, built web app, embedded worker,
fake backends, and a test account. Nothing is deployed and nothing leaves the machine.

  python scripts/serve_dev.py [--port 8000] [--blender "<cmd>"] [--ffmpeg /path/ffmpeg]

Sign in as admin@example.com / dev-password-123 . Needs `npm run build` in frontend/ first."""
import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--blender", default="")
    ap.add_argument("--ffmpeg", default="ffmpeg")
    a = ap.parse_args()
    data = tempfile.mkdtemp(prefix="loomform-dev-")
    os.environ.update({
        "LOOMFORM_DATA_DIR": data, "LOOMFORM_DATABASE_URL": f"sqlite:///{data}/dev.sqlite3", "LOOMFORM_EMBEDDED_WORKER": "true",
        "LOOMFORM_STATIC_DIR": str(ROOT / "frontend" / "dist"), "LOOMFORM_BLENDER_CMD": a.blender, "LOOMFORM_FFMPEG_CMD": a.ffmpeg,
        "LOOMFORM_DEFAULT_DAILY_JOBS": "200", "LOOMFORM_DEFAULT_MAX_ACTIVE_JOBS": "6"})
    os.environ.setdefault("LOOMFORM_ENABLED_BACKENDS", "fake,fake-img")  # fake-img needs a concept pick for text, like a real model
    sys.path.insert(0, str(ROOT / "backend"))
    from loomform.cli import create_admin
    from loomform.config import get_settings
    get_settings.cache_clear()
    create_admin("admin@example.com", "dev-password-123")
    import uvicorn
    from loomform.main import create_app
    print(f"Open http://127.0.0.1:{a.port}  (admin@example.com / dev-password-123)", flush=True)
    uvicorn.run(create_app(), host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
