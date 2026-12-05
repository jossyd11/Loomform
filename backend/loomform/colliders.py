"""Collision shapes for game engines: a convex hull, an oriented box, or several hulls."""
import numpy as np
from scipy.spatial import ConvexHull, QhullError

MAX_HULL_VERTICES = 64


def _directions(n: int) -> np.ndarray:
    i = np.arange(n) + 0.5
    phi = np.arccos(1 - 2 * i / n)
    theta = np.pi * (1 + 5 ** 0.5) * i
    return np.stack([np.cos(theta) * np.sin(phi), np.sin(theta) * np.sin(phi), np.cos(phi)], 1)


def convex_hull(points: np.ndarray, max_vertices: int = MAX_HULL_VERTICES) -> tuple[np.ndarray, np.ndarray, float]:
    """Returns (vertices, triangle indices with outward winding, volume)."""
    pts = np.unique(np.round(np.asarray(points, dtype=np.float64), 6), axis=0)
    if len(pts) < 4:
        raise ValueError("need at least four distinct points for a hull")
    hull = ConvexHull(pts)
    if len(hull.vertices) > max_vertices:  # keep the extreme point in each of many directions
        dirs = _directions(max_vertices)
        keep = np.unique(np.argmax(pts @ dirs.T, axis=0))
        pts = pts[keep]
        hull = ConvexHull(pts)
    verts = pts[hull.vertices]
    remap = {int(old): new for new, old in enumerate(hull.vertices)}
    tris = np.array([[remap[int(i)] for i in s] for s in hull.simplices])
    # make every triangle wind counter-clockwise seen from outside
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    n = np.cross(b - a, c - a)
    outward = (a + b + c) / 3 - verts.mean(axis=0)
    flip = np.einsum("ij,ij->i", n, outward) < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return verts.astype(np.float32), tris.astype(np.uint32), float(hull.volume)


def oriented_box(points: np.ndarray) -> dict:
    """Principal-axis box. Returns centre, three axes (rows) and half extents."""
    pts = np.asarray(points, dtype=np.float64)
    centre = pts.mean(axis=0)
    _, _, vt = np.linalg.svd(pts - centre, full_matrices=False)
    local = (pts - centre) @ vt.T
    lo, hi = local.min(0), local.max(0)
    mid = (lo + hi) / 2
    return {"center": (centre + mid @ vt).tolist(), "axes": vt.tolist(), "half_extents": ((hi - lo) / 2).tolist()}


def box_mesh(box: dict) -> tuple[np.ndarray, np.ndarray]:
    axes, h, c = np.array(box["axes"]), np.array(box["half_extents"]), np.array(box["center"])
    corners = np.array([[sx, sy, sz] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)], dtype=np.float64)
    verts = c + (corners * h) @ axes
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    tris = []
    for a, b, cc, d in quads:
        tris += [[a, b, cc], [a, cc, d]]
    tris = np.array(tris)
    t = verts[tris]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    flip = np.einsum("ij,ij->i", n, t.mean(1) - c) < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return verts.astype(np.float32), tris.astype(np.uint32)


def cluster(points: np.ndarray, k: int, iterations: int = 25) -> list[np.ndarray]:
    """Deterministic k-means: seeds are the points farthest from each other (farthest-point start)."""
    pts = np.asarray(points, dtype=np.float64)
    k = max(1, min(k, len(pts) // 8))
    seeds = [pts[np.argmax(np.linalg.norm(pts - pts.mean(0), axis=1))]]
    for _ in range(1, k):
        d = np.min([np.linalg.norm(pts - s, axis=1) for s in seeds], axis=0)
        seeds.append(pts[np.argmax(d)])
    cent = np.array(seeds)
    for _ in range(iterations):
        lab = np.argmin(((pts[:, None, :] - cent[None]) ** 2).sum(-1), axis=1)
        new = np.array([pts[lab == i].mean(0) if (lab == i).any() else cent[i] for i in range(k)])
        if np.allclose(new, cent):
            break
        cent = new
    return [pts[lab == i] for i in range(k) if (lab == i).sum() >= 4]


def build(points: np.ndarray, kind: str = "decomposed", parts: int = 8) -> dict:
    """kind: hull | box | decomposed. Returns {"kind", "shapes": [{"vertices", "faces", "volume"}], "box", "aabb"}."""
    pts = np.asarray(points, dtype=np.float64)
    aabb = {"min": pts.min(0).tolist(), "max": pts.max(0).tolist()}
    box = oriented_box(pts)
    if kind == "box":
        v, f = box_mesh(box)
        vol = float(np.prod(np.array(box["half_extents"]) * 2))
        shapes = [{"vertices": v, "faces": f, "volume": vol}]
    elif kind == "hull":
        v, f, vol = convex_hull(pts)
        shapes = [{"vertices": v, "faces": f, "volume": vol}]
    elif kind == "decomposed":
        shapes = []
        for group in cluster(pts, parts):
            try:
                v, f, vol = convex_hull(group, max_vertices=32)
            except (QhullError, ValueError):
                continue  # a flat or tiny cluster: its neighbours cover it
            shapes.append({"vertices": v, "faces": f, "volume": vol})
        if not shapes:
            v, f, vol = convex_hull(pts)
            shapes = [{"vertices": v, "faces": f, "volume": vol}]
    else:
        raise ValueError(f"unknown collider kind {kind!r}")
    return {"kind": kind, "shapes": shapes, "box": box, "aabb": aabb}


def to_json(result: dict) -> dict:
    return {"kind": result["kind"], "aabb": result["aabb"], "box": result["box"],
            "shapes": [{"vertices": s["vertices"].round(5).tolist(), "faces": s["faces"].tolist(), "volume": round(s["volume"], 8)}
                       for s in result["shapes"]]}
