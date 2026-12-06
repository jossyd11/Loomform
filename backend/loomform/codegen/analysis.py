"""Look at a picture and say what kind of thing it probably is. Used to choose a route (3D mesh
or procedural code) and to feed the code generator. Plain image statistics, no model."""
import io

import numpy as np
from PIL import Image

from ..imaging import key_cutout


def _cutout(png: bytes) -> tuple[np.ndarray, np.ndarray]:
    img = Image.open(io.BytesIO(png))
    img.thumbnail((256, 256))
    cut = key_cutout(img)
    a = np.asarray(cut)
    return a[..., :3], a[..., 3] > 127


def _boundary_straightness(mask: np.ndarray) -> float:
    """Share of the silhouette outline whose direction is (nearly) horizontal or vertical."""
    pad = np.pad(mask, 1)
    edge = mask & ~(pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:])
    ys, xs = np.nonzero(edge)
    if len(xs) < 20:
        return 0.0
    # run lengths: long horizontal or vertical runs of boundary pixels mean straight edges
    straight = 0
    for line in (edge, edge.T):
        for row in line:
            run = 0
            for v in np.append(row, False):
                if v:
                    run += 1
                else:
                    if run >= 8:
                        straight += run
                    run = 0
    return min(1.0, straight / len(xs))


def _palette(rgb: np.ndarray, mask: np.ndarray, k: int = 3) -> list[str]:
    px = rgb[mask].astype(np.float64)
    if len(px) < k:
        return ["#a0723c"]
    cent = px[np.linspace(0, len(px) - 1, k).astype(int)]
    for _ in range(12):
        lab = np.argmin(((px[:, None, :] - cent[None]) ** 2).sum(-1), axis=1)
        cent = np.array([px[lab == i].mean(0) if (lab == i).any() else cent[i] for i in range(k)])
    counts = np.bincount(lab, minlength=k)
    return ["#{:02x}{:02x}{:02x}".format(*(int(c) for c in cent[i])) for i in np.argsort(-counts)]


def analyse(png: bytes) -> dict:
    rgb, mask = _cutout(png)
    if mask.sum() < 50 or (mask.mean() > 0.98 and float(rgb.reshape(-1, 3).std(axis=0).mean()) < 6):
        raise ValueError("no object could be found in the picture")
    ys, xs = np.nonzero(mask)
    w, h = xs.max() - xs.min() + 1, ys.max() - ys.min() + 1
    crop = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    mirror = float(np.logical_and(crop, crop[:, ::-1]).sum() / max(np.logical_or(crop, crop[:, ::-1]).sum(), 1))
    # radius at 24 heights, as a fraction of the half-width: the outline of a spun (lathe) object
    rows = np.linspace(0, crop.shape[0] - 1, 24).astype(int)
    half = crop.shape[1] / 2
    profile = [round(float(crop[r].sum() / 2 / half), 3) for r in rows]  # top to bottom
    straight = _boundary_straightness(crop)
    flat = float(np.mean(np.std(rgb[mask].astype(float), axis=0)) / 128)  # low = a few flat colours
    return {"aspect_h_over_w": round(float(h / w), 3), "mirror_symmetry": round(mirror, 3), "straight_edges": round(straight, 3),
            "colour_spread": round(flat, 3), "profile_top_to_bottom": profile, "palette": _palette(rgb, mask),
            "rotational_likely": mirror > 0.88 and straight < 0.5}


def suggest_route(png: bytes) -> dict:
    """'code' for tidy hard-surface shapes (long straight edges, a few flat colours), else 'mesh'.
    It is a hint from simple image statistics, not a classifier: show it, never force it."""
    a = analyse(png)
    score = 0.6 * a["straight_edges"] + 0.4 * (1 - min(a["colour_spread"] * 2, 1))
    route = "code" if score > 0.55 else "mesh"
    reason = ("clean straight edges and flat colours suggest a hard-surface object" if route == "code"
              else "curved or textured outlines suggest an organic or detailed object")
    return {"route": route, "score": round(score, 3), "reason": reason, "features": {k: a[k] for k in ("straight_edges", "colour_spread", "mirror_symmetry")}}
