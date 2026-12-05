"""Texture baking without nvdiffrast. Written for Loomform (original code).

nvdiffrast (NVIDIA Source Code License, research/evaluation only) is what TRELLIS.2's stock
exporter uses to find which 3D point sits under each texel of the UV atlas. This module does
the same job with plain NumPy: rasterise the UV triangles, keep the face id and barycentric
weights per texel, then interpolate any per-vertex attribute at those texels."""
import numpy as np

_EPS = 1e-6
_MAX_VECTOR_SPAN = 48  # triangles wider than this many texels are rasterised one by one


def rasterize_uv(uvs: np.ndarray, faces: np.ndarray, size: int) -> tuple[np.ndarray, np.ndarray]:
    """Rasterise triangles given in UV space (0..1, v up) onto a size x size grid.

    Returns (face_id, bary): face_id is (size, size) int32 with -1 for empty texels, bary is
    (size, size, 3) float32 barycentric weights of the texel centre. When triangles overlap,
    the one with the higher index wins, so the result is deterministic."""
    uvs = np.asarray(uvs, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64)
    face_id = np.full((size, size), -1, dtype=np.int32)
    bary = np.zeros((size, size, 3), dtype=np.float32)
    if faces.size == 0:
        return face_id, bary
    p = uvs[faces] * size  # (F, 3, 2) in texel units; texel (i, j) has its centre at (j+.5, i+.5)
    x, y = p[..., 0], p[..., 1]
    area = (x[:, 1] - x[:, 0]) * (y[:, 2] - y[:, 0]) - (x[:, 2] - x[:, 0]) * (y[:, 1] - y[:, 0])
    ok = np.abs(area) > _EPS
    x0 = np.clip(np.floor(x.min(1) - 0.5).astype(np.int64), 0, size - 1)
    x1 = np.clip(np.ceil(x.max(1) - 0.5).astype(np.int64), 0, size - 1)
    y0 = np.clip(np.floor(y.min(1) - 0.5).astype(np.int64), 0, size - 1)
    y1 = np.clip(np.ceil(y.max(1) - 0.5).astype(np.int64), 0, size - 1)
    span = np.maximum(x1 - x0, y1 - y0) + 1
    ids = np.nonzero(ok)[0]

    small = ids[span[ids] <= _MAX_VECTOR_SPAN]
    large = ids[span[ids] > _MAX_VECTOR_SPAN]
    # Small triangles in buckets of equal window size, in index order inside each bucket.
    # Cross-bucket overlaps are resolved by comparing face ids when writing.
    for k in (2, 4, 8, 16, 32, 48):
        lo = k // 2 if k > 2 else 0
        sel = small[(span[small] > lo) & (span[small] <= k)]
        for start in range(0, len(sel), 20000):
            _raster_window(sel[start:start + 20000], k, x, y, area, x0, y0, size, face_id, bary)
    for f in large:
        _raster_window(np.array([f]), int(span[f]), x, y, area, x0, y0, size, face_id, bary)
    return face_id, bary


def _raster_window(sel, k, x, y, area, x0, y0, size, face_id, bary):
    if len(sel) == 0:
        return
    ar = np.arange(k)
    px = (x0[sel][:, None, None] + ar[None, None, :]) + np.zeros((1, k, 1), dtype=np.int64)
    py = (y0[sel][:, None, None] + ar[None, :, None]) + np.zeros((1, 1, k), dtype=np.int64)
    cx, cy = px + 0.5, py + 0.5
    xa, xb, xc = (x[sel, i][:, None, None] for i in range(3))
    ya, yb, yc = (y[sel, i][:, None, None] for i in range(3))
    a = area[sel][:, None, None]
    w1 = ((cx - xa) * (yc - ya) - (xc - xa) * (cy - ya)) / a
    w2 = ((xb - xa) * (cy - ya) - (cx - xa) * (yb - ya)) / a
    w0 = 1.0 - w1 - w2
    inside = (w0 >= -_EPS) & (w1 >= -_EPS) & (w2 >= -_EPS) & (px < size) & (py < size)
    fi, ri, ci = np.nonzero(inside)  # indices into (face, row-offset, col-offset)
    if len(fi) == 0:
        return
    row, col = py[fi, ri, ci], px[fi, ri, ci]
    fid = sel[fi].astype(np.int32)
    # Higher face index wins: process in ascending face order, then drop texels already held by a higher id.
    order = np.argsort(fid, kind="stable")
    fi, row, col, fid, ri, ci = fi[order], row[order], col[order], fid[order], ri[order], ci[order]
    keep = face_id[row, col] < fid
    fi, row, col, fid, ri, ci = fi[keep], row[keep], col[keep], fid[keep], ri[keep], ci[keep]
    face_id[row, col] = fid
    bary[row, col, 0] = w0[fi, ri, ci]
    bary[row, col, 1] = w1[fi, ri, ci]
    bary[row, col, 2] = w2[fi, ri, ci]


def interpolate(attr: np.ndarray, faces: np.ndarray, face_id: np.ndarray, bary: np.ndarray) -> np.ndarray:
    """Interpolate a per-vertex attribute (V, C) at every covered texel. Returns (size, size, C);
    uncovered texels are zero. Use `face_id >= 0` as the coverage mask."""
    attr = np.asarray(attr, dtype=np.float32)
    mask = face_id >= 0
    out = np.zeros(face_id.shape + (attr.shape[1],), dtype=np.float32)
    tri = np.asarray(faces)[face_id[mask]]  # (N, 3)
    out[mask] = (attr[tri] * bary[mask][..., None]).sum(axis=1)
    return out


def dilate(image: np.ndarray, mask: np.ndarray, iterations: int = 8) -> np.ndarray:
    """Spread colours outward from covered texels so bilinear filtering and mipmaps do not pull
    in black from the empty parts of the atlas. image: (H, W, C). mask: (H, W) bool."""
    img = image.astype(np.float32).copy()
    have = mask.copy()
    for _ in range(iterations):
        if have.all():
            break
        acc = np.zeros_like(img)
        cnt = np.zeros(have.shape, dtype=np.float32)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dy == 0 and dx == 0:
                    continue
                acc += _shift(img * have[..., None], dy, dx)
                cnt += _shift(have, dy, dx)
        fill = (~have) & (cnt > 0)
        img[fill] = acc[fill] / cnt[fill][:, None]
        have = have | fill
    return img.astype(image.dtype)


def _shift(a: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """Shift by (dy, dx) with zeros shifted in (no wrap-around at the atlas edge)."""
    out = np.zeros_like(a)
    h, w = a.shape[:2]
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[yd, xd] = a[ys, xs]
    return out
