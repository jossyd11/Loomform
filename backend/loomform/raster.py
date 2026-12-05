"""Texture baking and visibility without nvdiffrast. Written for Loomform (original code).

nvdiffrast (NVIDIA Source Code License, research/evaluation only) is what TRELLIS.2's stock
exporter uses to find which 3D point sits under each texel of the UV atlas. This module does
the same job with plain NumPy: rasterise triangles, keep the face id and barycentric weights
per pixel, then interpolate per-vertex attributes at those pixels. The same rasteriser, with
a depth test, gives the visibility maps needed for projecting the source picture."""
import numpy as np

_EPS = 1e-6
_MAX_VECTOR_SPAN = 48  # triangles wider than this many pixels are rasterised one by one


def _candidates(xy: np.ndarray, faces: np.ndarray, width: int, height: int):
    """Yield, per batch of triangles, arrays (face, row, col, w0, w1, w2) of every pixel centre
    that falls inside a triangle. Pixel (row, col) has its centre at (col + .5, row + .5)."""
    p = xy[faces]  # (F, 3, 2)
    x, y = p[..., 0], p[..., 1]
    area = (x[:, 1] - x[:, 0]) * (y[:, 2] - y[:, 0]) - (x[:, 2] - x[:, 0]) * (y[:, 1] - y[:, 0])
    ok = np.abs(area) > _EPS
    x0 = np.clip(np.floor(x.min(1) - 0.5).astype(np.int64), 0, width - 1)
    x1 = np.clip(np.ceil(x.max(1) - 0.5).astype(np.int64), 0, width - 1)
    y0 = np.clip(np.floor(y.min(1) - 0.5).astype(np.int64), 0, height - 1)
    y1 = np.clip(np.ceil(y.max(1) - 0.5).astype(np.int64), 0, height - 1)
    span = np.maximum(x1 - x0, y1 - y0) + 1
    ids = np.nonzero(ok)[0]
    small = ids[span[ids] <= _MAX_VECTOR_SPAN]
    large = ids[span[ids] > _MAX_VECTOR_SPAN]
    for k in (2, 4, 8, 16, 32, 48):
        lo = k // 2 if k > 2 else 0
        sel = small[(span[small] > lo) & (span[small] <= k)]
        for start in range(0, len(sel), 20000):
            yield from _window(sel[start:start + 20000], k, x, y, area, x0, y0, width, height)
    for f in large:
        yield from _window(np.array([f]), int(span[f]), x, y, area, x0, y0, width, height)


def _window(sel, k, x, y, area, x0, y0, width, height):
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
    inside = (w0 >= -_EPS) & (w1 >= -_EPS) & (w2 >= -_EPS) & (px < width) & (py < height)
    fi, ri, ci = np.nonzero(inside)
    if len(fi) == 0:
        return
    yield sel[fi].astype(np.int64), py[fi, ri, ci], px[fi, ri, ci], w0[fi, ri, ci], w1[fi, ri, ci], w2[fi, ri, ci]


def _resolve(face_id, bary, depth, rows, cols, fids, ws, z):
    """Write candidate pixels into the buffers. With z=None the highest face index wins; with z
    (depth per candidate) the smallest depth wins. Ties inside one batch are settled by sorting,
    never by the order NumPy happens to assign repeated indices."""
    if len(fids) == 0:
        return
    h, w = face_id.shape
    pix = rows * w + cols
    primary = fids.astype(np.float64) if z is None else -z  # larger primary wins
    order = np.lexsort((primary, pix))  # by pixel, then by primary ascending
    pix, rows, cols, fids, primary = pix[order], rows[order], cols[order], fids[order], primary[order]
    ws = ws[order]
    last = np.ones(len(pix), dtype=bool)
    last[:-1] = pix[:-1] != pix[1:]  # the winner of each pixel within this batch
    pix, rows, cols, fids, primary, ws = pix[last], rows[last], cols[last], fids[last], primary[last], ws[last]
    if z is None:
        beats = face_id[rows, cols] < fids
    else:
        beats = (face_id[rows, cols] < 0) | (-primary < depth[rows, cols])
    rows, cols, fids, primary, ws = rows[beats], cols[beats], fids[beats], primary[beats], ws[beats]
    face_id[rows, cols] = fids.astype(np.int32)
    bary[rows, cols] = ws.astype(np.float32)
    if z is not None:
        depth[rows, cols] = (-primary).astype(np.float32)


def rasterize_uv(uvs: np.ndarray, faces: np.ndarray, size: int) -> tuple[np.ndarray, np.ndarray]:
    """Rasterise triangles given in UV space (0..1) onto a size x size grid. Row r holds v = (r + .5) / size.

    Returns (face_id, bary): face_id is (size, size) int32 with -1 for empty texels, bary is
    (size, size, 3) float32 barycentric weights of the texel centre. When triangles overlap,
    the one with the higher index wins, so the result is deterministic."""
    uvs = np.asarray(uvs, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64)
    face_id = np.full((size, size), -1, dtype=np.int32)
    bary = np.zeros((size, size, 3), dtype=np.float32)
    if faces.size == 0:
        return face_id, bary
    for f, r, c, w0, w1, w2 in _candidates(uvs * size, faces, size, size):
        _resolve(face_id, bary, None, r, c, f, np.stack([w0, w1, w2], 1), None)
    return face_id, bary


def rasterize_zbuffer(xy: np.ndarray, z: np.ndarray, faces: np.ndarray, width: int, height: int):
    """Rasterise triangles given in pixel coordinates (x right, y down, pixel centres at +.5)
    with a depth test (smaller z is nearer). Returns (face_id, bary, depth); face_id is -1 where
    nothing was drawn and depth is +inf there."""
    xy = np.asarray(xy, dtype=np.float64)
    faces = np.asarray(faces, dtype=np.int64)
    z = np.asarray(z, dtype=np.float64)
    face_id = np.full((height, width), -1, dtype=np.int32)
    bary = np.zeros((height, width, 3), dtype=np.float32)
    depth = np.full((height, width), np.inf, dtype=np.float32)
    if faces.size == 0:
        return face_id, bary, depth
    for f, r, c, w0, w1, w2 in _candidates(xy, faces, width, height):
        ws = np.stack([w0, w1, w2], 1)
        zc = (z[faces[f]] * ws).sum(1)
        _resolve(face_id, bary, depth, r, c, f, ws, zc)
    return face_id, bary, depth


def interpolate(attr: np.ndarray, faces: np.ndarray, face_id: np.ndarray, bary: np.ndarray) -> np.ndarray:
    """Interpolate a per-vertex attribute (V, C) at every covered pixel. Returns (H, W, C);
    uncovered pixels are zero. Use `face_id >= 0` as the coverage mask."""
    attr = np.asarray(attr, dtype=np.float32)
    mask = face_id >= 0
    out = np.zeros(face_id.shape + (attr.shape[1],), dtype=np.float32)
    tri = np.asarray(faces)[face_id[mask]]  # (N, 3)
    out[mask] = (attr[tri] * bary[mask][..., None]).sum(axis=1)
    return out


def _shift(a: np.ndarray, dy: int, dx: int) -> np.ndarray:
    """Shift by (dy, dx) with zeros shifted in (no wrap-around at the atlas edge)."""
    out = np.zeros_like(a)
    h, w = a.shape[:2]
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[yd, xd] = a[ys, xs]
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
