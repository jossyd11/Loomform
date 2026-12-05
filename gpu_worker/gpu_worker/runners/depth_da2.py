"""Relative depth with Depth Anything V2 Small (Apache-2.0, about 99 MB). NOT tested in the
development sandbox. Only the Small checkpoint is allowed: the larger ones are CC-BY-NC."""
import io
import json
import os
import time
from pathlib import Path

import numpy as np
from PIL import Image

from loomform.gpu_protocol import WorkerMeta, WorkRequest

from .base import RunnerOutput

COMPONENTS = ["depth-anything-v2-small", "py-transformers", "loomform-gpu-worker"]


class DepthAnythingRunner:
    name = "depth-anything-v2-small"
    tasks = ("depth",)

    def __init__(self, weights_dir: Path):
        self.dir = Path(weights_dir)
        manifest = self.dir / "manifest.json"
        if not manifest.exists() or "depth" not in json.loads(manifest.read_text()).get("items", {}):
            raise RuntimeError(f"Depth weights not found in {self.dir}. Run: python -m gpu_worker.weights --group depth --i-approve")
        self.manifest = json.loads(manifest.read_text())
        self.pipe = None

    def _load(self):
        os.environ["HF_HUB_OFFLINE"] = "1"
        from transformers import pipeline

        self.pipe = pipeline(task="depth-estimation", model=str(self.dir / "depth-anything-v2-small"))

    def health(self) -> dict:
        return {"runner": self.name, "gpu": None, "loaded": self.pipe is not None}

    def run(self, req: WorkRequest, image_png, progress, check_cancel) -> RunnerOutput:
        t0 = time.monotonic()
        if self.pipe is None:
            progress("loading model", 0.1)
            self._load()
        check_cancel()
        progress("depth", 0.5)
        img = Image.open(io.BytesIO(image_png)).convert("RGB")
        depth = np.asarray(self.pipe(img)["depth"].resize(img.size), dtype=np.float32)
        lo, hi = float(depth.min()), float(depth.max())
        norm = (depth - lo) / max(hi - lo, 1e-6)  # 1 = nearest
        out = io.BytesIO()
        Image.fromarray((norm * 255).astype(np.uint8), "L").save(out, format="PNG")
        revisions = {k: v["revision"] for k, v in self.manifest["items"].items() if k == "depth"}
        meta = WorkerMeta(runner=self.name, components_used=list(COMPONENTS), model_revisions=revisions,
                          gpu_seconds=round(time.monotonic() - t0, 2), settings={"normalised": "min-max, 1 = near"},
                          stats={"size": list(img.size)}, simulated=False, tasks=list(self.tasks))
        return RunnerOutput({"depth": out.getvalue()}, meta)
