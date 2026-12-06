"""Finishing: clean, make LODs, paint the source pixels back on, map confidence, add colliders."""
import io
import json
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

from .. import blender, colliders
from ..finishing import as_array, build_lod
from ..glb import build_plain_meshes_glb
from ..gltf_io import read_glb_mesh
from ..imaging import key_cutout
from ..projection import confidence_image, fit_camera, project_source
from .io import JobFailed, JobIO

COMPONENTS = ["blender", "loomform-finishing", "py-numpy", "py-scipy", "py-pillow"]
MAX_SOURCE_SIDE = 1024
GAME_READY_FACES = 40_000


def _source(io_: JobIO) -> tuple[np.ndarray, np.ndarray] | None:
    """The picture the model came from, as (rgb uint8, alpha bool). Prefers the worker's cut-out."""
    cut = io_.parent_asset("cutout")
    if cut is not None:
        img = Image.open(io.BytesIO(io_.read_asset(cut.id))).convert("RGBA")
    else:
        parent = io_.parent()
        if not parent.input_asset_id:
            return None
        img = key_cutout(Image.open(io.BytesIO(io_.read_asset(parent.input_asset_id))))
    if max(img.size) > MAX_SOURCE_SIDE:
        s = MAX_SOURCE_SIDE / max(img.size)
        img = img.resize((round(img.size[0] * s), round(img.size[1] * s)), Image.LANCZOS)
    a = np.asarray(img)
    return a[..., :3].copy(), a[..., 3] > 127


def run(io_: JobIO) -> None:
    ctx, job = io_.ctx, io_.job
    opts = job.params
    comps = ctx.register.gate(COMPONENTS)
    parent = io_.parent()
    if parent.status != "succeeded":
        raise JobFailed("The model this job should finish is not ready.")
    glb_asset = io_.parent_asset("glb")
    if glb_asset is None:
        raise JobFailed("The parent job has no model to finish.")
    if not blender.available(ctx.settings):
        raise JobFailed("Finishing is not set up on this server (Blender is not configured).")

    io_.checkpoint()
    io_.report("clean and LODs", 0.1)
    with tempfile.TemporaryDirectory(prefix="lf-finish-") as tmp:
        tmp = Path(tmp)
        (tmp / "in.glb").write_bytes(io_.read_asset(glb_asset.id))
        try:
            stats = blender.run_script(ctx.settings, "finish_geometry.py", [
                "--in", str(tmp / "in.glb"), "--out", str(tmp / "out"), "--lod0", str(opts["lod0_faces"]),
                "--lod1", str(opts["lod1_faces"]), "--lod2", str(opts["lod2_faces"])], watch=io_.checkpoint)
        except blender.BlenderFailed as e:
            raise JobFailed(f"Cleaning the mesh failed: {e}") from e
        lods = {n: read_glb_mesh((tmp / "out" / f"{n}.glb").read_bytes()) for n in ("lod0", "lod1", "lod2")}

    lod0 = lods["lod0"]
    if lod0.uvs is None or lod0.base_color is None:
        raise JobFailed("The cleaned mesh lost its texture.")
    base = lod0.base_color.convert("RGB")
    if base.size[0] != base.size[1]:  # atlases are square; UV space is 0..1 either way
        base = base.resize((max(base.size), max(base.size)), Image.LANCZOS)
    mr = lod0.metallic_roughness
    report: dict = {"parent_job": parent.id, "blender": stats, "projection": {"applied": False}}
    warnings: list[str] = []

    io_.checkpoint()
    io_.report("source pixels", 0.45)
    confidence_png = None
    src = _source(io_) if opts.get("project_source", True) else None
    tex = as_array(base)
    if src is None:
        reason = "projection is switched off" if not opts.get("project_source", True) else "there is no source picture"
        report["projection"] = {"applied": False, "reason": reason}
        warnings.append(f"Source pixels were not applied because {reason}.")
    else:
        rgb, alpha = src
        fit = fit_camera(lods["lod2"].positions, lods["lod2"].faces, alpha, rgb, lods["lod2"].uvs, tex)
        report["projection"] = {"applied": False, "camera_iou": round(fit.iou, 3), "colour_error": fit.colour_error,
                                "candidates": fit.candidates}
        if fit.ok:
            proj = project_source(lod0.positions, lod0.faces, lod0.uvs, tex, fit.camera, rgb, alpha)
            tex = proj.texture
            report["projection"].update({"applied": True, **proj.summary})
            confidence_png = confidence_image(proj)
            if proj.summary["needs_back_view"]:
                warnings.append("Less than 55% of the surface was seen in the picture. Upload a picture of the back to improve it.")
        else:
            reason = f"the picture's camera could not be matched to the model (silhouette overlap {fit.iou:.2f}, needs 0.70)"
            report["projection"]["reason"] = reason
            warnings.append("Source pixels were not applied: " + reason + ".")
    if confidence_png is None:  # nothing was seen: everything is a guess
        from ..raster import rasterize_uv
        fid, _ = rasterize_uv(lod0.uvs, lod0.faces, tex.shape[0])
        confidence_png = np.zeros(tex.shape, dtype=np.uint8)
        confidence_png[fid >= 0, 0] = 255

    io_.checkpoint()
    io_.report("texture and size", 0.65)
    tex_img = Image.fromarray(tex)
    max_bytes = int(opts["max_mb"] * 1_000_000)
    sizes = {"lod0": (opts["max_texture"], max_bytes), "lod1": (min(opts["max_texture"], 1024), None), "lod2": (min(opts["max_texture"], 512), None)}
    finals, infos = {}, {}
    for name, mesh in lods.items():
        mesh.base_color = tex_img
        side, cap = sizes[name]
        finals[name], infos[name] = build_lod(mesh, tex_img, mr, side, cap, extras={"loomform": {"job": job.id, "lod": name}}, name=name)
    gates = {  # "a prop is under 40k faces and 5 MB" (the byte limit is an option, 5 MB by default)
        "lod0_faces": {"limit": GAME_READY_FACES, "value": infos["lod0"]["faces"]},
        "lod0_bytes": {"limit": max_bytes, "value": infos["lod0"]["bytes"]},
    }
    for g in gates.values():
        g["ok"] = g["value"] <= g["limit"]
    if not gates["lod0_faces"]["ok"]:
        warnings.append(f"LOD0 has {infos['lod0']['faces']} faces; the game-ready budget is 40,000.")
    if not gates["lod0_bytes"]["ok"]:
        warnings.append(f"LOD0 is {infos['lod0']['bytes'] / 1e6:.1f} MB; the budget is {opts['max_mb']} MB.")
    report.update({"lods": infos, "gates": gates, "warnings": warnings, "game_ready": all(g["ok"] for g in gates.values())})

    io_.checkpoint()
    io_.report("colliders", 0.85)
    col = colliders.build(lods["lod1"].positions, opts["collider"], opts["collider_parts"])
    prefix = "UBX" if opts["collider"] == "box" else "UCX"  # Unreal's names for box and convex collision meshes
    col_glb = build_plain_meshes_glb(
        [(f"{prefix}_prop_{i:02d}", s["vertices"].astype("<f4").tobytes(), s["faces"].astype("<u4").tobytes()) for i, s in enumerate(col["shapes"])],
        extras={"loomform": {"collider": opts["collider"]}}, generator="Loomform colliders")
    report["collider"] = {"kind": opts["collider"], "shapes": len(col["shapes"]), "aabb": col["aabb"]}

    for name in ("lod0", "lod1", "lod2"):
        io_.store(name, finals[name], "model/gltf-binary", "glb")
    io_.store("confidence", _png(confidence_png), "image/png", "png")
    io_.store("collider", json.dumps(colliders.to_json(col)).encode(), "application/json", "json")
    io_.store("collider_glb", col_glb, "model/gltf-binary", "glb")
    io_.store("report", json.dumps(report, indent=2).encode(), "application/json", "json")
    lod0_asset = io_.assets_of(job.id, "lod0")[-1]
    io_.write_passport(
        components=comps, backend_id="finishing", backend_version="1", settings=dict(opts),
        outputs={"lod0_sha256": lod0_asset.sha256, "lod0_bytes": lod0_asset.size, "game_ready": report["game_ready"]},
        runtime={"blender": stats.get("blender"), "projection": report["projection"], "warnings": warnings},
        input_sha256=glb_asset.sha256)
    io_.finish()


def _png(arr: np.ndarray) -> bytes:
    out = io.BytesIO()
    Image.fromarray(arr).save(out, format="PNG")
    return out.getvalue()
