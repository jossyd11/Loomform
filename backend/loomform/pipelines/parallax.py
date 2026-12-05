"""Looping depth-parallax video from one picture. Depth comes from the 3D model made from that
picture (best: it is consistent with the picture), from a depth model, or from a silhouette dome."""
import io
import json

import numpy as np
from PIL import Image

from .. import parallax as px
from ..backends.base import RunContext
from ..imaging import key_cutout
from ..gltf_io import read_glb_mesh
from ..projection import fit_camera
from ..raster import dilate, rasterize_zbuffer
from .io import JobFailed, JobIO

COMPONENTS = ["ffmpeg", "loomform-finishing", "py-numpy", "py-pillow"]


def _load_source(io_: JobIO) -> Image.Image:
    data = io_.input_image()
    if data is None and io_.job.parent_job_id:
        parent = io_.parent()
        data = io_.read_asset(parent.input_asset_id) if parent.input_asset_id else None
    if data is None:
        raise JobFailed("There is no picture to animate.")
    return Image.open(io.BytesIO(data)).convert("RGB")


def depth_from_mesh(glb: bytes, rgb: np.ndarray, alpha: np.ndarray) -> tuple[np.ndarray | None, dict]:
    """Render the model's depth from the camera that made the picture. None if no camera matches."""
    mesh = read_glb_mesh(glb)
    tex = np.asarray(mesh.base_color.convert("RGB")) if mesh.base_color is not None else None
    fit = fit_camera(mesh.positions, mesh.faces, alpha, rgb if tex is not None else None, mesh.uvs if tex is not None else None, tex)
    info = {"camera_iou": round(fit.iou, 3), "camera_ok": fit.ok}
    if not fit.ok:
        return None, info
    h, w = alpha.shape
    x, y, d = fit.camera.project(mesh.positions)
    fid, _, zbuf = rasterize_zbuffer(np.stack([x, y], 1), d, mesh.faces, w, h)
    covered = fid >= 0
    if not covered.any():
        return None, info
    lo, hi = float(zbuf[covered].min()), float(zbuf[covered].max())
    depth = np.where(covered, 1.0 - (zbuf - lo) / max(hi - lo, 1e-9), 0.0).astype(np.float32)
    depth = np.where(covered, 0.15 + 0.85 * depth, 0.0)  # keep the model clearly in front of the background
    gap = alpha & ~covered  # the model is a little smaller than its picture: extend its edge depth outward
    if gap.any():
        depth = dilate(depth[..., None], covered | ~alpha, 6)[..., 0] * np.where(alpha | covered, 1.0, 0.0)
    return depth.astype(np.float32), info


def run(io_: JobIO) -> None:
    ctx, job = io_.ctx, io_.job
    opts = job.params
    comps = ctx.register.gate(COMPONENTS)
    img = _load_source(io_)
    s = opts["max_side"]
    scale = min(1.0, s / max(img.size))
    w, h = max(2, int(img.size[0] * scale) // 2 * 2), max(2, int(img.size[1] * scale) // 2 * 2)  # H.264 needs even sizes
    img = img.resize((w, h), Image.LANCZOS)
    rgb = np.asarray(img)

    io_.checkpoint()
    io_.report("depth", 0.1)
    source = opts.get("depth_source", "auto")
    depth, info, notes, extra_comps, runtime = None, {}, [], [], {}
    parent = io_.parent() if job.parent_job_id else None
    if source in ("auto", "mesh") and parent is not None:
        glb_asset = io_.parent_asset("glb")
        cut = io_.parent_asset("cutout")
        if glb_asset is not None:
            if cut is not None:
                alpha = np.asarray(Image.open(io.BytesIO(io_.read_asset(cut.id))).convert("RGBA").resize((w, h)))[..., 3] > 127
            else:
                alpha = np.asarray(key_cutout(img))[..., 3] > 127
            depth, info = depth_from_mesh(io_.read_asset(glb_asset.id), rgb, alpha)
            if depth is not None:
                info["source"] = "mesh"
            else:
                notes.append("The 3D model could not be lined up with the picture, so a simpler depth was used.")
        elif source == "mesh":
            raise JobFailed("The parent job has no 3D model to take depth from.")
    elif source == "mesh":
        raise JobFailed("Depth from a 3D model needs a finished 3D job to start from.")
    if depth is None:
        bid = ctx.settings.default_depth_backend if source in ("auto", "mesh") else None
        bid = {"model": next((k for k in ctx.depth_backends if k != "heuristic"), None), "heuristic": "heuristic"}.get(source, bid)
        be = ctx.depth_backends.get(bid or "")
        if be is None:
            raise JobFailed("That kind of depth is not available on this server.")
        prov = be.provenance()
        extra_comps = ctx.register.gate(prov.components)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        res = be.run(job.id, buf.getvalue(), RunContext(report=lambda label, p: io_.report(label, 0.1 + 0.2 * p), checkpoint=io_.checkpoint,
                                                        remember=io_.remember, recall=io_.recall, charge=io_.add_gpu_seconds))
        io_.add_gpu_seconds(res.gpu_seconds_used)
        depth = np.asarray(Image.fromarray((np.clip(res.depth, 0, 1) * 255).astype(np.uint8)).resize((w, h), Image.BILINEAR), dtype=np.float32) / 255.0
        info = {"source": prov.backend_id}
        runtime = res.notes
    if float(np.ptp(depth)) < 0.02:
        raise JobFailed("The depth map is flat, so there is nothing to move.")

    params = px.ParallaxParams(seconds=opts["seconds"], fps=opts["fps"], amplitude=opts["amplitude"], path=opts["path"], focus=opts["focus"])
    seen: dict[str, np.ndarray] = {}

    def frames():
        for i, f in enumerate(px.render_frames(rgb, depth, params)):
            io_.checkpoint()
            io_.report("rendering", 0.3 + 0.55 * i / params.frames)
            if i in (0, 1):
                seen[str(i)] = f
            seen["last"] = f
            yield f

    try:
        video = px.encode_mp4(ctx.settings, frames(), w, h, params.fps)
    except px.VideoError as e:
        raise JobFailed(f"Could not make the video: {e}") from e
    seam = px.loop_seam_ratio(seen["0"], seen["1"], seen["last"])

    io_.report("saving", 0.92)
    depth_png = io.BytesIO()
    Image.fromarray((np.clip(depth, 0, 1) * 255).astype(np.uint8), "L").save(depth_png, format="PNG")
    poster = io.BytesIO()
    Image.fromarray(seen["0"]).save(poster, format="PNG")
    io_.store("video", video, "video/mp4", "mp4")
    io_.store("depth", depth_png.getvalue(), "image/png", "png")
    io_.store("poster", poster.getvalue(), "image/png", "png")
    report = {"size": [w, h], "frames": params.frames, "fps": params.fps, "seconds": params.seconds, "amplitude": params.amplitude,
              "path": params.path, "focus": params.focus, "depth": info, "loop_seam_ratio": round(seam, 3),
              "seamless": bool(0.5 < seam < 1.6), "notes": notes, "video_bytes": len(video)}
    io_.store("report", json.dumps(report, indent=2).encode(), "application/json", "json")
    vid = io_.assets_of(job.id, "video")[-1]
    io_.write_passport(components=comps + extra_comps, backend_id="parallax", backend_version="1", settings=dict(opts),
                       outputs={"video_sha256": vid.sha256, "video_bytes": vid.size, "seamless": report["seamless"]},
                       runtime={**runtime, "depth": info, "notes": notes}, input_sha256=io_.input_sha256() or
                       (io_.asset_info(io_.parent().input_asset_id).sha256 if parent is not None and parent.input_asset_id else None))
    io_.finish()
