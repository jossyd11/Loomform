"""Fake backend: no GPU, no model. Produces a valid textured GLB (a cube wearing the
input picture, or a colour pattern derived from the prompt). It exists so the whole
pipeline (queue, limits, storage, passport, viewer) can be tested for free."""
import hashlib
import io
import time

from PIL import Image, ImageDraw

from ..glb import build_textured_cube_glb
from .base import Backend, BackendStatus, Estimate, JobRequest, Provenance, RunContext, RunResult

FAIL_MARKER = "[fail]"  # a prompt containing this makes the fake backend fail (tests)


class FakeBackend(Backend):
    id = "fake"
    version = "1"
    accepts_text = True
    components = ["loomform-fake-backend", "py-pillow"]

    def __init__(self, step_delay: float = 0.0):
        self.step_delay = step_delay

    def check(self) -> BackendStatus:
        return BackendStatus(True, "fake backend, always available")

    def estimate(self, req: JobRequest) -> Estimate:
        return Estimate(gpu_seconds=5.0, usd=0.0)

    def _texture(self, req: JobRequest) -> bytes:
        if req.image_png:
            img = Image.open(io.BytesIO(req.image_png)).convert("RGBA").resize((256, 256))
        else:
            digest = hashlib.sha256(f"{req.prompt}|{req.seed}".encode()).digest()
            base = tuple(digest[:3])
            img = Image.new("RGBA", (256, 256), base + (255,))
            d = ImageDraw.Draw(img)
            for i in range(4):
                shade = tuple((c + 24 * i) % 256 for c in digest[3:6])
                d.rectangle([i * 32, i * 32, 255 - i * 32, 255 - i * 32], outline=shade + (255,), width=6)
        out = io.BytesIO()
        img.save(out, format="PNG")
        return out.getvalue()

    def run(self, req: JobRequest, ctx: RunContext) -> RunResult:
        if req.prompt and FAIL_MARKER in req.prompt.lower():
            raise RuntimeError("fake backend: requested failure")
        steps = ["analyse", "reconstruct", "texture", "export"]
        for i, name in enumerate(steps):
            ctx.checkpoint()
            ctx.report(name, i / len(steps))
            if self.step_delay:
                time.sleep(self.step_delay)
        glb = build_textured_cube_glb(self._texture(req), extras={"loomform": req.extras})
        return RunResult(glb=glb, gpu_seconds_used=5.0, notes={"simulated": True})

    def provenance(self) -> Provenance:
        return Provenance(self.id, self.version, list(self.components), {"geometry": "unit cube", "simulated": True})


class FakeImageOnlyBackend(FakeBackend):
    """The fake backend, but like a real model it cannot start from text alone, so text goes through
    concept pictures. For demos and tests of the approval step without a GPU."""
    id = "fake-img"
    accepts_text = False
