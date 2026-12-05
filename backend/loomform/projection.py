"""Truth pixels and the confidence map. Original code.

Given a generated mesh and the picture it came from, work out where the picture's camera was
(by matching silhouettes, and colours to tell front from back), then paint the picture's own
pixels onto every surface that camera could see. What the camera could not see stays as the
model guessed it, and the confidence map says so.

Camera model: orthographic. World Y is up. The object is turned by `yaw` about Y, then tipped
by `pitch` about X (positive pitch means the camera looks down on it). Pixel x grows to the
right and y grows downward. A smaller depth is nearer to the camera."""
from dataclasses import dataclass

import numpy as np

from .raster import interpolate, rasterize_uv, rasterize_zbuffer

GRID = 96  # size of the canonical frame used for silhouette matching


@dataclass
class Camera:
    yaw: float
    pitch: float
    scale: float = 1.0  # pixels per world unit
    cx: float = 0.0  # pixel position of the world origin
    cy: float = 0.0

    def rotation(self) -> np.ndarray:
        cy, sy, cp, sp = np.cos(self.yaw), np.sin(self.yaw), np.cos(self.pitch), np.sin(self.pitch)
        ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
        rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
        return rx @ ry

    def to_camera(self, p: np.ndarray) -> np.ndarray:
        """World points (N, 3) -> camera space (x right, y up, z toward the viewer)."""
        return np.asarray(p, dtype=np.float64) @ self.rotation().T

    def project(self, p: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        c = self.to_camera(p)
        return self.cx + self.scale * c[:, 0], self.cy - self.scale * c[:, 1], -c[:, 2]


def _mask_bbox(mask: np.ndarray) -> tuple[int, int, int, int]:
    ys, xs = np.nonzero(mask)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _canonical(mask: np.ndarray) -> np.ndarray:
    """Crop to the bounding box, centre in a square, scale the long side to GRID - 4 pixels."""
    x0, y0, x1, y1 = _mask_bbox(mask)
    crop = mask[y0:y1, x0:x1]
    side = max(crop.shape)
    s = (GRID - 4) / side
    out = np.zeros((GRID, GRID), dtype=bool)
    ys, xs = np.nonzero(crop)
    cy = ((ys + 0.5 - crop.shape[0] / 2) * s + GRID / 2).astype(int)
    cx = ((xs + 0.5 - crop.shape[1] / 2) * s + GRID / 2).astype(int)
    ok = (cy >= 0) & (cy < GRID) & (cx >= 0) & (cx < GRID)
    out[cy[ok], cx[ok]] = True
    # fill the pinholes that point-sampling leaves when the shape was shrunk
    for _ in range(1):
        padded = np.pad(out, 1)
        out |= padded[:-2, 1:-1] & padded[2:, 1:-1] & padded[1:-1, :-2] & padded[1:-1, 2:]
    return out


def _grid_projection(p: np.ndarray, yaw: float, pitch: float):
    """Project vertices with a unit-scale camera and fit them into the GRID frame the same way
    _canonical fits the picture. Returns xy in grid pixels, depth, and the frame transform."""
    cam = Camera(yaw, pitch, 1.0, 0.0, 0.0)
    x, y, d = cam.project(p)
    w, h = x.max() - x.min(), y.max() - y.min()
    s = (GRID - 4) / max(w, h, 1e-9)
    gx = (x - (x.max() + x.min()) / 2) * s + GRID / 2
    gy = (y - (y.max() + y.min()) / 2) * s + GRID / 2
    return np.stack([gx, gy], 1), d, (s, (x.max() + x.min()) / 2, (y.max() + y.min()) / 2)


DENSE_FACES = 6000  # above this, triangles are tiny and drawing every vertex as a dot is enough


def _shift_or(m: np.ndarray) -> np.ndarray:
    padded = np.pad(m, 1)
    return m | padded[:-2, 1:-1] | padded[2:, 1:-1] | padded[1:-1, :-2] | padded[1:-1, 2:]


def _silhouette(p: np.ndarray, faces: np.ndarray, yaw: float, pitch: float) -> np.ndarray:
    gxy, _, _ = _grid_projection(p, yaw, pitch)
    if len(faces) > DENSE_FACES:
        m = np.zeros((GRID, GRID), dtype=bool)
        m[np.clip(gxy[:, 1].astype(int), 0, GRID - 1), np.clip(gxy[:, 0].astype(int), 0, GRID - 1)] = True
        closed = _shift_or(m)  # close pinholes between dots: grow by a pixel, then shrink by a pixel
        return _erode_once(closed)
    fid, _ = rasterize_uv(gxy / GRID, faces, GRID)
    return fid >= 0


def _erode_once(m: np.ndarray) -> np.ndarray:
    padded = np.pad(m, 1)
    return m & padded[:-2, 1:-1] & padded[2:, 1:-1] & padded[1:-1, :-2] & padded[1:-1, 2:]


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    inter = np.logical_and(a, b).sum()
    union = np.logical_or(a, b).sum()
    return float(inter / union) if union else 0.0


def render_colour(p: np.ndarray, faces: np.ndarray, uvs: np.ndarray, tex: np.ndarray, yaw: float, pitch: float):
    """Render the textured mesh into the GRID frame. Returns (rgb float 0..1, mask)."""
    gxy, depth, _ = _grid_projection(p, yaw, pitch)
    fid, bary, _ = rasterize_zbuffer(gxy, depth, faces, GRID, GRID)
    mask = fid >= 0
    uv = interpolate(uvs, faces, fid, bary)[mask]
    h, w = tex.shape[:2]
    col = np.clip((uv[:, 0] * w).astype(int), 0, w - 1)
    row = np.clip((uv[:, 1] * h).astype(int), 0, h - 1)
    out = np.zeros((GRID, GRID, 3), dtype=np.float32)
    out[mask] = tex[row, col, :3] / 255.0
    return out, mask


def _canonical_rgb(rgb: np.ndarray, mask: np.ndarray) -> np.ndarray:
    x0, y0, x1, y1 = _mask_bbox(mask)
    crop, cm = rgb[y0:y1, x0:x1], mask[y0:y1, x0:x1]
    side = max(crop.shape[:2])
    s = (GRID - 4) / side
    out = np.zeros((GRID, GRID, 3), dtype=np.float32)
    ys, xs = np.nonzero(cm)
    cy = ((ys + 0.5 - crop.shape[0] / 2) * s + GRID / 2).astype(int)
    cx = ((xs + 0.5 - crop.shape[1] / 2) * s + GRID / 2).astype(int)
    ok = (cy >= 0) & (cy < GRID) & (cx >= 0) & (cx < GRID)
    out[cy[ok], cx[ok]] = crop[ys[ok], xs[ok]] / 255.0
    return out


@dataclass
class CameraFit:
    camera: Camera
    iou: float
    colour_error: float | None
    ok: bool
    candidates: list


def fit_camera(p: np.ndarray, faces: np.ndarray, alpha: np.ndarray, rgb: np.ndarray | None = None,
               uvs: np.ndarray | None = None, tex: np.ndarray | None = None, min_iou: float = 0.7) -> CameraFit:
    """Find the camera that best explains the picture. alpha: (H, W) bool, True on the object.
    rgb (H, W, 3) uint8 plus uvs and tex (T, T, 3) uint8 let colours separate front from back."""
    target = _canonical(alpha)
    yaws = np.radians(np.arange(0, 360, 5))
    pitches = np.radians([-20, -10, 0, 10, 20, 30])
    scored = []
    for yaw in yaws:
        for pitch in pitches:
            scored.append((_iou(_silhouette(p, faces, yaw, pitch), target), float(yaw), float(pitch)))
    scored.sort(reverse=True)
    refined = []
    for _, yaw0, pitch0 in scored[:8]:
        best = (-1.0, yaw0, pitch0)
        for dy in np.radians(np.arange(-5, 5.1, 1.0)):
            for dp in np.radians(np.arange(-5, 5.1, 2.5)):
                v = _iou(_silhouette(p, faces, yaw0 + dy, pitch0 + dp), target)
                if v > best[0]:
                    best = (v, yaw0 + dy, pitch0 + dp)
        refined.append(best)
    refined.sort(reverse=True)
    top = refined[0][0]
    pool = [r for r in refined if r[0] >= top - 0.06]
    colour = None
    chosen = pool[0]
    if rgb is not None and uvs is not None and tex is not None and len(pool) > 1:
        src = _canonical_rgb(rgb, alpha)
        errs = []
        for iou, yaw, pitch in pool:
            img, m = render_colour(p, faces, uvs, tex, yaw, pitch)
            both = m & target
            errs.append(float(np.abs(img[both] - src[both]).mean()) if both.any() else 1.0)
        k = int(np.argmin(errs))
        chosen, colour = pool[k], errs[k]
    elif rgb is not None and uvs is not None and tex is not None:
        img, m = render_colour(p, faces, uvs, tex, chosen[1], chosen[2])
        both = m & target
        colour = float(np.abs(img[both] - _canonical_rgb(rgb, alpha)[both]).mean()) if both.any() else None
    iou, yaw, pitch = chosen
    # translate/scale into the real picture: match the projected bounding box to the object's bounding box
    cam0 = Camera(yaw, pitch, 1.0, 0.0, 0.0)
    x, y, _ = cam0.project(p)
    x0, y0, x1, y1 = _mask_bbox(alpha)
    s = max(x1 - x0, y1 - y0) / max(x.max() - x.min(), y.max() - y.min(), 1e-9)
    cam = Camera(yaw, pitch, s, (x0 + x1) / 2 - s * (x.max() + x.min()) / 2, (y0 + y1) / 2 + s * (y.max() + y.min()) / 2)
    return CameraFit(cam, float(iou), colour, iou >= min_iou, [(round(float(np.degrees(c[1])) % 360, 1), round(float(np.degrees(c[2])), 1), round(c[0], 3)) for c in refined[:4]])


def _erode(mask: np.ndarray, n: int) -> np.ndarray:
    out = mask.copy()
    for _ in range(n):
        padded = np.pad(out, 1)
        out = out & padded[:-2, 1:-1] & padded[2:, 1:-1] & padded[1:-1, :-2] & padded[1:-1, 2:]
    return out


def _bilinear(img: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    h, w = img.shape[:2]
    x = np.clip(x - 0.5, 0, w - 1.001)
    y = np.clip(y - 0.5, 0, h - 1.001)
    x0, y0 = x.astype(int), y.astype(int)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    a = img[y0, x0].astype(np.float32)
    b = img[y0, x0 + 1].astype(np.float32)
    c = img[y0 + 1, x0].astype(np.float32)
    d = img[y0 + 1, x0 + 1].astype(np.float32)
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy


@dataclass
class Projection:
    texture: np.ndarray  # (S, S, 3) uint8, the atlas with the picture's pixels painted in
    seen: np.ndarray  # (S, S) float32, 0 = guessed, 1 = seen head-on
    covered: np.ndarray  # (S, S) bool, texels that belong to the mesh
    summary: dict


def project_source(p: np.ndarray, faces: np.ndarray, uvs: np.ndarray, tex: np.ndarray, camera: Camera,
                   rgb: np.ndarray, alpha: np.ndarray, strength: float = 0.9, min_facing: float = 0.25,
                   edge_margin: int = 3) -> Projection:
    """Paint the picture onto every texel the camera could see. tex: (S, S, 3) uint8 atlas;
    uvs follow glTF (v = 0 is the top row)."""
    size = tex.shape[0]
    h, w = alpha.shape
    face_id, bary = rasterize_uv(uvs, faces, size)
    covered = face_id >= 0

    # world position and facing of each texel
    pos = interpolate(p, faces, face_id, bary)[covered]
    tri = p[faces]
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    area = np.linalg.norm(fn, axis=1) / 2
    fn = fn / np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
    # make normals point outward: away from the mesh centre (works for closed, mostly convex props)
    centre = p.mean(axis=0)
    flip = np.einsum("ij,ij->i", fn, tri.mean(axis=1) - centre) < 0
    fn[flip] *= -1
    nrm_cam = camera.to_camera(fn[face_id[covered]])
    facing = nrm_cam[:, 2]  # > 0 means the surface points toward the camera

    x, y, depth = camera.project(pos)
    xi, yi = np.floor(x).astype(int), np.floor(y).astype(int)
    inside = (xi >= 0) & (xi < w) & (yi >= 0) & (yi < h)

    # depth buffer of the whole mesh seen from the camera
    vx, vy, vd = camera.project(p)
    _, _, zbuf = rasterize_zbuffer(np.stack([vx, vy], 1), vd, faces, w, h)
    tol = 0.01 * float(np.ptp(vd) or 1.0)
    xs, ys = np.clip(xi, 0, w - 1), np.clip(yi, 0, h - 1)
    visible = inside & (depth <= zbuf[ys, xs] + tol)
    ok_alpha = _erode(alpha, edge_margin)[ys, xs]
    weight = np.where(visible & ok_alpha & (facing > min_facing), np.clip((facing - min_facing) / 0.5, 0, 1), 0.0).astype(np.float32)

    texel_rgb = tex[covered][:, :3].astype(np.float32)
    src = _bilinear(rgb[..., :3], x, y)
    strong = weight > 0.5
    if strong.sum() > 50:  # match the picture's lighting to the model's albedo
        gain = np.clip(texel_rgb[strong].mean(0) / np.maximum(src[strong].mean(0), 1.0), 0.6, 1.6)
        src = np.clip(src * gain, 0, 255)
    mix = (strength * weight)[:, None]
    new = texel_rgb * (1 - mix) + src * mix
    out = tex[..., :3].copy()
    out[covered] = np.clip(new, 0, 255).astype(np.uint8)
    seen = np.zeros((size, size), dtype=np.float32)
    seen[covered] = weight

    # area-weighted summary: each texel stands for (face area / texels in that face)
    counts = np.bincount(face_id[covered], minlength=len(faces)).astype(np.float64)
    tw = (area / np.maximum(counts, 1))[face_id[covered]]
    total = float(tw.sum()) or 1.0
    seen_frac = float(tw[weight > 0].sum() / total)
    strongly = float(tw[weight > 0.5].sum() / total)
    summary = {"seen_fraction": round(seen_frac, 4), "well_seen_fraction": round(strongly, 4),
               "guessed_fraction": round(1 - seen_frac, 4), "needs_back_view": seen_frac < 0.55,
               "camera": {"yaw_deg": round(float(np.degrees(camera.yaw)) % 360, 1), "pitch_deg": round(float(np.degrees(camera.pitch)), 1)}}
    return Projection(out, seen, covered, summary)


def confidence_image(proj: Projection) -> np.ndarray:
    """RGB atlas: green = seen in the picture, red = guessed by the model, black = unused texels."""
    img = np.zeros(proj.seen.shape + (3,), dtype=np.uint8)
    g = (np.clip(proj.seen, 0, 1) * 255).astype(np.uint8)
    img[..., 1] = np.where(proj.covered, g, 0)
    img[..., 0] = np.where(proj.covered, 255 - g, 0)
    return img
