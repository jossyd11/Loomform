"""Small image helpers shared by the API and the worker. No models, no GPU."""
import io

import numpy as np
from PIL import Image


def png_bytes(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue()


def key_cutout(img: Image.Image, tolerance: float = 40.0) -> Image.Image:
    """Very simple background removal: if the picture already has transparency, keep it;
    otherwise treat the median corner colour as the background. Good for product-style
    pictures on a plain backdrop and for tests. It is not a segmentation model."""
    rgba = img.convert("RGBA")
    a = np.asarray(rgba)
    if (a[..., 3] < 255).any():
        return rgba
    h, w = a.shape[:2]
    corners = np.stack([a[0, 0, :3], a[0, w - 1, :3], a[h - 1, 0, :3], a[h - 1, w - 1, :3]]).astype(np.float32)
    bg = np.median(corners, axis=0)
    dist = np.linalg.norm(a[..., :3].astype(np.float32) - bg, axis=-1)
    out = a.copy()
    out[..., 3] = np.where(dist < tolerance, 0, 255).astype(np.uint8)
    if (out[..., 3] > 0).sum() < 0.01 * h * w:  # nothing left: do not return an empty cut-out
        return rgba
    return Image.fromarray(out, "RGBA")
