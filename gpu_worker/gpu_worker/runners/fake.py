"""CPU stand-in for the TRELLIS.2 runner. It speaks exactly the same protocol and returns a
real GLB (a UV sphere wearing the cut-out picture), so everything around it can be tested
without a GPU. Results are labelled simulated."""
import io
import time

import numpy as np
from PIL import Image

from loomform.glb import build_pbr_glb
from loomform.gpu_protocol import WorkerMeta, WorkRequest

from ..cutout import key_cutout, png_bytes
from .base import Cancelled, RunnerOutput

FAIL_SEED = 31337  # a job with this seed fails on purpose (tests)
SLOW_SEED = 31338  # a job with this seed takes `slow_seconds` (tests of cancel and timeout)


class FakeRunner:
    name = "fake"

    def __init__(self, step_seconds: float = 0.0, slow_seconds: float = 5.0):
        self.step_seconds = step_seconds
        self.slow_seconds = slow_seconds

    def health(self) -> dict:
        return {"runner": self.name, "gpu": None}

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

    def run(self, image_png, req: WorkRequest, progress, check_cancel) -> RunnerOutput:
        if req.seed == FAIL_SEED:
            raise RuntimeError("fake runner: requested failure")
        steps = ["cutout", "shape", "texture", "export"]
        started = time.monotonic()
        img = Image.open(io.BytesIO(image_png))
        cut = key_cutout(img)
        for i, name in enumerate(steps):
            check_cancel()
            progress(name, i / len(steps))
            wait = self.slow_seconds if req.seed == SLOW_SEED else self.step_seconds
            if wait:
                end = time.monotonic() + wait / len(steps)
                while time.monotonic() < end:
                    check_cancel()
                    time.sleep(0.02)
        tex = Image.new("RGB", cut.size, (128, 128, 128))
        tex.paste(cut.convert("RGB"), mask=cut.split()[3])
        tex = tex.resize((256, 256))
        mr = Image.new("RGB", (4, 4), (0, 200, 0))  # G = roughness 0.78, B = metallic 0
        pos, nor, uv, idx = self._sphere()
        glb = build_pbr_glb(pos.tobytes(), nor.tobytes(), uv.tobytes(), idx.tobytes(), png_bytes(tex), png_bytes(mr),
                            extras={"loomform": {"runner": self.name, "simulated": True}}, generator="Loomform fake GPU runner")
        meta = WorkerMeta(runner=self.name, components_used=["loomform-gpu-worker"], gpu_name=None,
                          gpu_seconds=round(time.monotonic() - started + 5.0, 2),  # pretend a 5 s floor
                          settings={"pipeline_type": req.pipeline_type, "texture_size": req.texture_size,
                                    "target_faces": req.target_faces, "seed": req.seed},
                          stats={"vertices": len(pos), "faces": len(idx)}, simulated=True)
        return RunnerOutput(glb=glb, cutout_png=png_bytes(cut), meta=meta)
