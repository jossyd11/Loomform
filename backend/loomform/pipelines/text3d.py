"""Text -> concept pictures -> (you pick one) -> 3D. Bad ideas fail cheaply: only the concept
step runs before you approve, and the 3D budget is reserved at approval, not before."""
from ..backends.base import ConceptRequest, RunContext
from ..licensing import LicenceGateError
from .io import AwaitApproval, JobFailed, JobIO
from .mesh import run_mesh_stages


def run(io: JobIO) -> None:
    job, ctx = io.job, io.ctx
    cid = job.params.get("concept_backend") or ctx.settings.default_concept_backend
    cb = ctx.concept_backends.get(cid)
    if cb is None:
        raise LicenceGateError(f"concept backend {cid!r} is not enabled")
    prov = cb.provenance()
    components = ctx.register.gate(prov.components)
    rnd = int(job.params.get("round", 0))

    if not io.has("concepts"):
        io.checkpoint()
        io.report("concepts", 0.05)
        req = ConceptRequest(job.id, job.prompt or "", (job.seed + rnd * 1000) % (2**31), 4, ctx.settings.concept_image_size, rnd)
        res = cb.run(req, RunContext(report=lambda label, p: io.report(label, 0.05 + 0.9 * p), checkpoint=io.checkpoint,
                                     remember=io.remember, recall=io.recall, charge=io.add_gpu_seconds))
        io.checkpoint()
        if len(res.images) != req.n:
            raise JobFailed("The concept step returned the wrong number of pictures.")
        ids = [io.store("concept", img, "image/png", "png") for img in res.images]
        io.add_gpu_seconds(res.gpu_seconds_used)
        io.set("concept_runtime", res.notes)
        io.set("concepts", ids)

    selected = job.params.get("selected")
    ids = io.get("concepts")
    if selected is None:
        raise AwaitApproval
    if not isinstance(selected, int) or not 0 <= selected < len(ids):
        raise JobFailed("The chosen concept does not exist.")
    chosen = io.asset_info(ids[selected])
    image = io.read_asset(chosen.id)
    concept_runtime = io.get("concept_runtime") or {}
    run_mesh_stages(io, image, chosen.sha256, extra={
        "components": components,
        "components_used": concept_runtime.get("components_used") or [c["id"] for c in components],
        "settings": {"concept_backend": prov.backend_id, "concept_settings": prov.settings, "selected_concept": selected, "round": rnd},
        "runtime": {"concepts": concept_runtime},
    })
    io.finish()
