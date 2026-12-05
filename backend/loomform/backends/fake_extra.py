"""CPU backends for the concept and depth steps. They are real code paths with no model."""
import io

import numpy as np
from PIL import Image

from ..depth import dome_depth
from ..imaging import key_cutout
from .base import (BackendStatus, ConceptBackend, ConceptRequest, ConceptResult, DepthBackend, DepthResult,
                   Estimate, Provenance, RunContext)
from .fake_art import concept_images

FAIL_MARKER = "[fail]"


class FakeConceptBackend(ConceptBackend):
    id = "fake"
    version = "1"
    components = ["loomform-fake-backend", "py-pillow"]

    def check(self) -> BackendStatus:
        return BackendStatus(True, "fake concept backend, always available")

    def estimate(self, req: ConceptRequest) -> Estimate:
        return Estimate(3.0, 0.0)

    def provenance(self) -> Provenance:
        return Provenance(self.id, self.version, list(self.components), {"images": 4, "simulated": True})

    def run(self, req: ConceptRequest, ctx: RunContext) -> ConceptResult:
        if FAIL_MARKER in req.prompt.lower():
            raise RuntimeError("fake concept backend: requested failure")
        ctx.checkpoint()
        ctx.report("concepts", 0.5)
        imgs = concept_images(req.prompt, req.seed + req.round * 1000, req.n, min(req.size, 512))
        return ConceptResult(imgs, 3.0, {"simulated": True, "runner": "fake"})


class HeuristicDepthBackend(DepthBackend):
    """Dome-from-silhouette depth. Runs on the API host's CPU, needs no model. It makes a flat
    cut-out look like a soft solid. It is a placeholder for a real depth model on busy pictures."""
    id = "heuristic"
    version = "1"
    components = ["loomform-fake-backend", "py-numpy", "py-pillow"]

    def check(self) -> BackendStatus:
        return BackendStatus(True, "silhouette dome, no model")

    def estimate(self) -> Estimate:
        return Estimate(1.0, 0.0)

    def provenance(self) -> Provenance:
        return Provenance(self.id, self.version, list(self.components), {"method": "silhouette dome", "simulated": True})

    def run(self, job_id: str, image_png: bytes, ctx: RunContext) -> DepthResult:
        ctx.checkpoint()
        img = key_cutout(Image.open(io.BytesIO(image_png)))
        depth = dome_depth(np.asarray(img)[..., 3])
        return DepthResult(depth, 1.0, {"simulated": True, "runner": "heuristic"})
