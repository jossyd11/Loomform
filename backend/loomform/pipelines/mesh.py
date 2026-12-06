"""Image (or text, for the fake backend) -> GLB, with cut-out and licence passport."""
from ..backends.base import JobRequest, RunContext
from ..licensing import LicenceGateError
from .io import JobIO


def run_mesh_stages(io: JobIO, image: bytes | None, source_sha256: str | None, extra: dict | None = None) -> None:
    """Stages: licence_gate, generate, passport. Safe to run again after an interruption."""
    job, ctx = io.job, io.ctx
    backend = ctx.backends.get(job.backend)
    if backend is None:
        raise LicenceGateError(f"backend {job.backend!r} is not enabled")
    prov = backend.provenance()

    io.checkpoint()
    if not io.has("licence_gate"):
        io.report("licence_gate", 0.05)
        io.set("licence_gate", [c["id"] for c in ctx.register.gate(prov.components)])
    components = ctx.register.gate(prov.components)

    if not io.has("glb_asset"):
        req = JobRequest(job.id, "image" if image else job.input_type, job.prompt, image, job.seed, job.params,
                         extras={"passport_id": job.id, "components": [c["id"] for c in components]})
        rc = RunContext(report=lambda label, p: io.report(label, 0.1 + 0.8 * p), checkpoint=io.checkpoint,
                        remember=io.remember, recall=io.recall, charge=io.add_gpu_seconds)
        result = backend.run(req, rc)
        io.checkpoint()
        for kind, (data, ctype) in result.extra_assets.items():
            io.store(kind, data, ctype, ctype.split("/")[-1])
        aid = io.store("glb", result.glb, "model/gltf-binary", "glb")
        io.set("runtime", result.notes)
        io.add_gpu_seconds(result.gpu_seconds_used)
        io.update(progress=0.92)
        io.set("glb_asset", aid)

    if not io.has("passport_asset"):
        io.checkpoint()
        io.report("passport", 0.95)
        glb = io.asset_info(io.get("glb_asset"))
        runtime = dict(io.get("runtime") or {})
        settings = {**prov.settings, **job.params}
        all_components = list(components)
        if extra:  # a step before the mesh (concept pictures) took part: say so in the passport
            seen = {c["id"] for c in all_components}
            all_components += [c for c in extra["components"] if c["id"] not in seen]
            if "components_used" in runtime:
                runtime["components_used"] = sorted(set(runtime["components_used"]) | set(extra["components_used"]))
            runtime.update(extra.get("runtime", {}))
            settings.update(extra.get("settings", {}))
        aid = io.write_passport(
            components=all_components, backend_id=prov.backend_id, backend_version=prov.backend_version,
            settings=settings, outputs={"glb_sha256": glb.sha256, "glb_bytes": glb.size},
            runtime=runtime, input_sha256=source_sha256)
        io.set("passport_asset", aid)


def run(io: JobIO) -> None:
    run_mesh_stages(io, io.input_image(), io.input_sha256())
    io.finish()
