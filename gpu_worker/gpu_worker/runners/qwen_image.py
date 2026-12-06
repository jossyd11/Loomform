"""Concept images with Qwen-Image (Apache-2.0). NOT tested in the development sandbox: it needs
a large GPU and about 58 GB of weights. The call pattern follows the model card.
Memory: the 20B-parameter transformer alone is about 41 GB in bf16, so plan for a 48 GB card
or accept CPU offload. I have not measured either."""
import io
import json
import os
import time
from pathlib import Path

from loomform.gpu_protocol import WorkerMeta, WorkRequest

from .base import RunnerOutput

COMPONENTS = ["qwen-image-weights", "py-diffusers", "loomform-gpu-worker"]


class QwenImageRunner:
    name = "qwen-image"
    tasks = ("concepts",)

    def __init__(self, weights_dir: Path):
        self.dir = Path(weights_dir)
        manifest = self.dir / "manifest.json"
        if not manifest.exists() or "qwen-image" not in json.loads(manifest.read_text()).get("items", {}):
            raise RuntimeError(f"Qwen-Image weights not found in {self.dir}. Run: python -m gpu_worker.weights --group qwen-image --i-approve")
        self.manifest = json.loads(manifest.read_text())
        self.pipe = None

    def _load(self):
        os.environ["HF_HUB_OFFLINE"] = "1"
        import torch
        from diffusers import DiffusionPipeline

        self.pipe = DiffusionPipeline.from_pretrained(str(self.dir / "qwen-image"), torch_dtype=torch.bfloat16)
        self.pipe.enable_model_cpu_offload()  # keeps peak GPU memory down at the cost of speed

    def health(self) -> dict:
        try:
            import torch
            gpu = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
        except Exception:
            gpu = None
        return {"runner": self.name, "gpu": gpu, "loaded": self.pipe is not None}

    def run(self, req: WorkRequest, image_png, progress, check_cancel) -> RunnerOutput:
        import torch

        t0 = time.monotonic()
        if self.pipe is None:
            progress("loading model", 0.02)
            self._load()
        files = {}
        size = (req.image_size // 16) * 16
        for i in range(req.n_images):
            check_cancel()
            progress(f"image {i + 1} of {req.n_images}", 0.05 + 0.9 * i / req.n_images)
            gen = torch.Generator(device="cuda").manual_seed(req.seed + i)
            img = self.pipe(prompt=req.prompt, negative_prompt=" ", width=size, height=size,
                            num_inference_steps=40, true_cfg_scale=4.0, generator=gen).images[0]
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            files[f"concept_{i}"] = buf.getvalue()
        revisions = {k: v["revision"] for k, v in self.manifest["items"].items() if k == "qwen-image"}
        meta = WorkerMeta(runner=self.name, components_used=list(COMPONENTS), model_revisions=revisions,
                          gpu_name=torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
                          gpu_seconds=round(time.monotonic() - t0, 2),
                          settings={"steps": 40, "true_cfg_scale": 4.0, "size": size, "seed": req.seed},
                          stats={"images": len(files)}, simulated=False, tasks=list(self.tasks))
        return RunnerOutput(files, meta)
