"""Storm-ready props: split into pieces, give them mass and break points, check them in a wind test,
and optionally add a swaying rig."""
import json
import tempfile
from pathlib import Path

import numpy as np

from .. import blender, windsim
from .io import JobFailed, JobIO

COMPONENTS = ["blender", "loomform-finishing", "py-numpy", "py-scipy"]
WIND_CHECKS = (10, 25, 40, 60)


def _to_yup(verts: np.ndarray) -> np.ndarray:
    """Blender's Z-up -> glTF's Y-up, to match the numbers Blender reports."""
    return np.stack([verts[:, 0], verts[:, 2], -verts[:, 1]], axis=1)


def run(io_: JobIO) -> None:
    ctx, job = io_.ctx, io_.job
    opts = job.params
    comps = ctx.register.gate(COMPONENTS)
    parent = io_.parent()
    glb_asset = io_.parent_asset("glb")
    if parent.status != "succeeded" or glb_asset is None:
        raise JobFailed("There is no finished 3D model to split into pieces.")
    if not blender.available(ctx.settings):
        raise JobFailed("Props are not set up on this server (Blender is not configured).")
    glb = io_.read_asset(glb_asset.id)

    io_.checkpoint()
    io_.report("splitting into pieces", 0.15)
    with tempfile.TemporaryDirectory(prefix="lf-props-") as tmp:
        tmp = Path(tmp)
        (tmp / "in.glb").write_bytes(glb)
        try:
            res = blender.run_script(ctx.settings, "fracture.py", ["--in", str(tmp / "in.glb"), "--out", str(tmp / "o"),
                                                                   "--pieces", str(opts["pieces"]), "--seed", str(job.seed % 100000)], watch=io_.checkpoint)
        except blender.BlenderFailed as e:
            raise JobFailed(f"Could not split the model: {e}") from e
        pieces_glb = (tmp / "o" / "pieces.glb").read_bytes()
        npz = np.load(tmp / "o" / "parts.npz")
        geom = {k: (_to_yup(npz[k]) if k.startswith("v") else npz[k]) for k in npz.files}

        rigged = None
        if opts.get("rig") == "sway":
            io_.checkpoint()
            io_.report("rigging", 0.55)
            try:
                rig_res = blender.run_script(ctx.settings, "rig.py", ["--in", str(tmp / "in.glb"), "--out", str(tmp / "rigged.glb"),
                                                                      "--bones", str(opts["rig_bones"])], watch=io_.checkpoint)
                rigged = ((tmp / "rigged.glb").read_bytes(), rig_res)
            except blender.BlenderFailed as e:
                raise JobFailed(f"Could not rig the model: {e}") from e

    io_.checkpoint()
    io_.report("mass and break points", 0.7)
    props = windsim.build_props(res, geom, height_m=opts["height_m"], material=opts["material"], fragility=opts["fragility"],
                                ground=opts["ground"])
    if not res.get("watertight"):
        props["notes"].append("The source mesh was not watertight. Some pieces may be open shells and their mass is an estimate.")
    if any(not p["closed"] for p in props["parts"]):
        props["notes"].append("Some pieces are not closed solids; their volume (and so mass) is estimated from their bounding box.")
    checks = []
    for w in WIND_CHECKS:
        r = windsim.simulate(props, float(w), duration=5.0)
        checks.append({"wind_ms": w, "verdict": r["verdict"], "detached": len(r["detached"])})
    report = {"pieces": len(props["parts"]), "joints": len(props["joints"]), "total_mass_kg": props["total_mass_kg"],
              "breaking_wind_ms": windsim.breaking_wind(props), "wind_checks": checks, "notes": props["notes"],
              "rig": ({"kind": "sway chain", "bones": opts["rig_bones"], "needs_review": True,
                       "note": "A bending chain along the tallest direction. Not a character rig. Review it before shipping."}
                      if rigged else None)}

    io_.report("saving", 0.9)
    io_.store("props_glb", pieces_glb, "model/gltf-binary", "glb")
    io_.store("props", json.dumps(props).encode(), "application/json", "json")
    io_.store("report", json.dumps(report, indent=2).encode(), "application/json", "json")
    if rigged:
        io_.store("rigged_glb", rigged[0], "model/gltf-binary", "glb")
    pg = io_.assets_of(job.id, "props_glb")[-1]
    io_.write_passport(components=comps, backend_id="props", backend_version="1", settings=dict(opts),
                       outputs={"props_glb_sha256": pg.sha256, "parts": len(props["parts"]), "total_mass_kg": props["total_mass_kg"]},
                       runtime={"blender": res.get("blender"), "breaking_wind_ms": report["breaking_wind_ms"], "notes": props["notes"]},
                       input_sha256=glb_asset.sha256)
    io_.finish()
