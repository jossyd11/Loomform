"""TRELLIS.2 runner. NOT tested in the development sandbox: it needs a 24 GB NVIDIA GPU, CUDA,
the TRELLIS.2 environment and the downloaded weights. Everything it calls around the model
(protocol, exporter maths, GLB writer) is tested on CPU; the model calls below follow the
TRELLIS.2 README and source at commit 75fbf0183001ed9876c8dbb35de6b68552ee08bd."""
import io
import json
import os
import time
from pathlib import Path

from PIL import Image

from loomform.gpu_protocol import WorkerMeta, WorkRequest

from ..cutout import png_bytes
from ..export import extract_glb_cuda
from .base import RunnerOutput

COMPONENTS = ["trellis2-code", "trellis2-4b-weights", "trellis-image-large-ss-decoder", "dinov3-vitl16",
              "birefnet", "flexgemm", "cumesh", "o-voxel", "loomform-gpu-worker"]


class Trellis2Runner:
    name = "trellis2"
    tasks = ("mesh",)

    def __init__(self, weights_dir: Path):
        self.dir = Path(weights_dir)
        manifest = self.dir / "manifest.json"
        if not manifest.exists():
            raise RuntimeError(f"No weights found in {self.dir}. Run: python -m gpu_worker.weights --i-approve")
        self.manifest = json.loads(manifest.read_text())
        self.pipeline = None

    def _load(self):
        # The weights are local. Refuse any network fetch so nothing unreviewed is downloaded at run time.
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
        os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
        from trellis2.pipelines import Trellis2ImageTo3DPipeline  # noqa: PLC0415

        self.pipeline = Trellis2ImageTo3DPipeline.from_pretrained(str(self.dir / "trellis2-4b"))
        self.pipeline.cuda()

    def health(self) -> dict:
        try:
            import torch
            gpu = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
        except Exception:
            gpu = None
        return {"runner": self.name, "gpu": gpu, "loaded": self.pipeline is not None}

    def run(self, req: WorkRequest, image_png: bytes, progress, check_cancel) -> RunnerOutput:
        import torch

        t0 = time.monotonic()
        if self.pipeline is None:
            progress("loading models", 0.02)
            self._load()
        check_cancel()
        img = Image.open(io.BytesIO(image_png)).convert("RGBA")
        has_alpha = min(img.getchannel("A").getextrema()) < 255
        progress("cutout", 0.08)
        if has_alpha:
            cut = img  # the user supplied a cut-out
        else:
            rembg = self.pipeline.rembg_model
            rembg.to("cuda")
            cut = rembg(img.convert("RGB"))  # BiRefNet; returns RGBA
            rembg.cpu()
        check_cancel()
        progress("shape and texture", 0.15)
        # Cancel cannot interrupt inside the model call; it takes effect right after.
        mesh = self.pipeline.run(cut, seed=req.seed, pipeline_type=req.pipeline_type, preprocess_image=True)[0]
        check_cancel()
        progress("export", 0.75)
        glb, stats = extract_glb_cuda(mesh, req.target_faces, req.texture_size, extras={"loomform": {"runner": self.name}})
        gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
        torch.cuda.empty_cache()
        revisions = {k: v["revision"] for k, v in self.manifest["items"].items()}
        meta = WorkerMeta(
            runner=self.name, components_used=list(COMPONENTS), model_revisions=revisions, gpu_name=gpu_name,
            gpu_seconds=round(time.monotonic() - t0, 2),
            settings={"pipeline_type": req.pipeline_type, "texture_size": req.texture_size,
                      "target_faces": req.target_faces, "seed": req.seed, "exporter": "loomform-uvbake"},
            stats=stats, simulated=False, tasks=list(self.tasks))
        return RunnerOutput({"glb": glb, "cutout": png_bytes(cut)}, meta)
