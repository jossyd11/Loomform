"""CPU stand-in for the real runners. It speaks exactly the same protocol and returns real
files (a GLB, PNGs), so everything around it can be tested without a GPU.
Results are labelled simulated."""
import io
import time

import numpy as np
from PIL import Image

from loomform.backends.fake_art import concept_images
from loomform.depth import dome_depth
from loomform.glb import build_pbr_glb
from loomform.gpu_protocol import WorkerMeta, WorkRequest

from ..cutout import key_cutout, png_bytes
from .base import RunnerOutput

FAIL_SEED = 31337  # a job with this seed fails on purpose (tests)
SLOW_SEED = 31338  # a job with this seed takes `slow_seconds` (tests of cancel and timeout)


class FakeRunner:
    name = "fake"
    tasks = ("mesh", "concepts", "depth")

    def __init__(self, step_seconds: float = 0.0, slow_seconds: float = 5.0):
        self.step_seconds = step_seconds
        self.slow_seconds = slow_seconds

    def health(self) -> dict:
        return {"runner": self.name, "gpu": None}

    def _steps(self, req, names, progress, check_cancel):
        if req.seed == FAIL_SEED:
            raise RuntimeError("fake runner: requested failure")
        for i, name in enumerate(names):
            check_cancel()
            progress(name, i / len(names))
            wait = self.slow_seconds if req.seed == SLOW_SEED else self.step_seconds
            if wait:
                end = time.monotonic() + wait / len(names)
                while time.monotonic() < end:
                    check_cancel()
                    time.sleep(0.02)

    def _meta(self, req, started, stats):
        return WorkerMeta(runner=self.name, components_used=["loomform-gpu-worker"], gpu_name=None,
                          gpu_seconds=round(time.monotonic() - started + 5.0, 2),  # pretend a 5 s floor
                          settings={"task": req.task, "seed": req.seed, "pipeline_type": req.pipeline_type,
                                    "texture_size": req.texture_size, "target_faces": req.target_faces},
                          stats=stats, simulated=True, tasks=list(self.tasks))

    def run(self, req: WorkRequest, image_png, progress, check_cancel) -> RunnerOutput:
        started = time.monotonic()
        if req.task == "concepts":
            self._steps(req, ["prompt", "sample", "decode"], progress, check_cancel)
            imgs = concept_images(req.prompt or "", req.seed, req.n_images, min(req.image_size, 512))
            files = {f"concept_{i}": b for i, b in enumerate(imgs)}
            return RunnerOutput(files, self._meta(req, started, {"images": len(imgs)}))
        if req.task == "depth":
            self._steps(req, ["depth"], progress, check_cancel)
            img = key_cutout(Image.open(io.BytesIO(image_png)))
            depth = dome_depth(np.asarray(img)[..., 3])
            png = png_bytes(Image.fromarray((depth * 255).astype(np.uint8), "L"))
            return RunnerOutput({"depth": png}, self._meta(req, started, {"size": list(img.size)}))
        self._steps(req, ["cutout", "shape", "texture", "export"], progress, check_cancel)
        cut = key_cutout(Image.open(io.BytesIO(image_png)))
        tex = Image.new("RGB", cut.size, (128, 128, 128))
        tex.paste(cut.convert("RGB"), mask=cut.split()[3])
        tex = tex.resize((256, 256))
        mr = Image.new("RGB", (4, 4), (0, 200, 0))  # G = roughness 0.78, B = metallic 0
        pos, nor, uv, idx = self._sphere()
        glb = build_pbr_glb(pos.tobytes(), nor.tobytes(), uv.tobytes(), idx.tobytes(), png_bytes(tex), png_bytes(mr),
                            extras={"loomform": {"runner": self.name, "simulated": True}}, generator="Loomform fake GPU runner")
        return RunnerOutput({"glb": glb, "cutout": png_bytes(cut)},
                            self._meta(req, started, {"vertices": len(pos), "faces": len(idx)}))

    def _sphere(self, rings: int = 24, segments: int = 48):
        v = np.linspace(0, 1, rings + 1)
        u = np.linspace(0, 1, segments + 1)
        uu, vv = np.meshgrid(u, v)
        theta, phi = uu * 2 * np.pi, vv * np.pi
        x, y, z = np.sin(phi) * np.cos(theta), np.cos(phi), np.sin(phi) * np.sin(theta)
        pos = np.stack([x, y, z], -1).reshape(-1, 3) * 0.5
        nor = np.stack([x, y, z], -1).reshape(-1, 3)
        uv = np.stack([uu, vv], -1).reshape(-1, 2)
        idx = []
        for r in range(rings):
            for s in range(segments):
                a = r * (segments + 1) + s
                b = a + segments + 1
                idx += [[a, b, a + 1], [a + 1, b, b + 1]]
        return pos.astype("<f4"), nor.astype("<f4"), uv.astype("<f4"), np.array(idx, dtype="<u4")
