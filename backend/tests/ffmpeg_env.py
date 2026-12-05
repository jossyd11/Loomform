"""Finds ffmpeg and ffprobe for the tests. Set LOOMFORM_TEST_FFMPEG_DIR to a folder that has both."""
import os
import shutil
from pathlib import Path


def tools() -> tuple[str, str] | None:
    folder = os.environ.get("LOOMFORM_TEST_FFMPEG_DIR") or "/projects/sandbox/.tools/ffmpeg/bin"
    f, p = Path(folder) / "ffmpeg", Path(folder) / "ffprobe"
    if f.exists() and p.exists():
        return str(f), str(p)
    a, b = shutil.which("ffmpeg"), shutil.which("ffprobe")
    return (a, b) if a and b else None
