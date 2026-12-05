"""One module per job kind. Each exposes `run(io)`. The registry is filled lazily so a kind
that needs optional tools (Blender, ffmpeg) only imports them when such a job runs."""
import importlib
from collections.abc import Callable

KINDS = ("mesh", "text3d", "finish", "code", "parallax", "props")


def pipeline_for(kind: str) -> Callable:
    if kind not in KINDS:
        raise ValueError(f"unknown job kind {kind!r}")
    return importlib.import_module(f"loomform.pipelines.{kind}").run
