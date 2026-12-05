"""Depth helpers that need no model. A depth map here is a float array in [0, 1] where 1 is
nearest the camera. `dome_depth` is a deliberately simple prior: the further a pixel is inside
the silhouette, the nearer it is, which inflates a flat cut-out into a soft dome."""
import numpy as np


def distance_inside(mask: np.ndarray) -> np.ndarray:
    """Two-pass chamfer distance (in pixels) from each True pixel to the nearest False pixel.
    Pixels on the image border count as touching the outside."""
    h, w = mask.shape
    padded = np.pad(mask, 1, constant_values=False)
    d = np.where(padded, float(h + w + 4), 0.0).astype(np.float32)
    a, b = 1.0, 1.4142
    for y in range(1, h + 1):
        up = d[y - 1]
        row = d[y]
        np.minimum(row[1:-1], up[1:-1] + a, out=row[1:-1])
        np.minimum(row[1:-1], up[:-2] + b, out=row[1:-1])
        np.minimum(row[1:-1], up[2:] + b, out=row[1:-1])
        for x in range(1, w + 1):
            v = row[x - 1] + a
            if v < row[x]:
                row[x] = v
    for y in range(h, 0, -1):
        dn = d[y + 1]
        row = d[y]
        np.minimum(row[1:-1], dn[1:-1] + a, out=row[1:-1])
        np.minimum(row[1:-1], dn[:-2] + b, out=row[1:-1])
        np.minimum(row[1:-1], dn[2:] + b, out=row[1:-1])
        for x in range(w, 0, -1):
            v = row[x + 1] + a
            if v < row[x]:
                row[x] = v
    return d[1:-1, 1:-1]


def dome_depth(alpha: np.ndarray) -> np.ndarray:
    """alpha: (H, W) uint8 or bool. Returns (H, W) float32 depth in [0, 1]; background is 0."""
    mask = alpha > 127 if alpha.dtype != bool else alpha
    if not mask.any():
        return np.zeros(mask.shape, dtype=np.float32)
    dist = distance_inside(mask)
    peak = dist.max()
    t = np.clip(dist / max(peak, 1.0), 0.0, 1.0)
    dome = np.sqrt(1.0 - (1.0 - t) ** 2)  # circular profile: steep at the rim, flat on top
    return np.where(mask, 0.15 + 0.85 * dome, 0.0).astype(np.float32)
