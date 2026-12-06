"""Turn a cleaned mesh and its textures into game-ready files, and check them against budgets."""
import io

import numpy as np
from PIL import Image

from .glb import build_pbr_glb
from .gltf_io import MeshData


def _encode(img: Image.Image, fmt: str, quality: int = 90) -> tuple[bytes, str]:
    out = io.BytesIO()
    if fmt == "jpeg":
        img.convert("RGB").save(out, format="JPEG", quality=quality, optimize=True)
        return out.getvalue(), "image/jpeg"
    img.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue(), "image/png"


def _fit(img: Image.Image, side: int) -> Image.Image:
    side = max(8, min(side, max(img.size)))
    return img if side >= max(img.size) else img.resize((side, side) if img.size[0] == img.size[1] else
                                                         (side, max(8, round(side * img.size[1] / img.size[0]))), Image.LANCZOS)


def build_lod(mesh: MeshData, base: Image.Image, mr: Image.Image | None, max_texture: int, max_bytes: int | None,
              extras: dict | None = None, name: str = "lod") -> tuple[bytes, dict]:
    """Make one GLB. If it is over max_bytes, shrink the colour texture step by step:
    PNG, then JPEG at 90 and 80, then half the size, down to 256 pixels. Returns (glb, info)."""
    side = min(max_texture, max(base.size))
    steps = 0
    while True:
        for fmt, q in (("png", 0), ("jpeg", 90), ("jpeg", 80)):
            base_bytes, base_mime = _encode(_fit(base, side), fmt, q)
            mr_bytes, mr_mime = (None, "image/png")
            if mr is not None:
                mr_bytes, mr_mime = _encode(_fit(mr, max(64, side // 2)), "png")
            glb = build_pbr_glb(mesh.positions.astype("<f4").tobytes(), mesh.normals.astype("<f4").tobytes(),
                                mesh.uvs.astype("<f4").tobytes(), mesh.faces.astype("<u4").tobytes(), base_bytes, mr_bytes,
                                extras=extras, base_color_mime=base_mime, metallic_roughness_mime=mr_mime,
                                generator=f"Loomform finishing ({name})")
            info = {"bytes": len(glb), "faces": int(len(mesh.faces)), "texture_px": side, "texture_format": base_mime.split("/")[1],
                    "shrink_steps": steps}
            if max_bytes is None or len(glb) <= max_bytes:
                return glb, info
        if side <= 256:
            info["over_budget"] = True
            return glb, info
        side //= 2
        steps += 1


def as_array(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("RGB"), dtype=np.uint8)
