import numpy as np
import pytest

from loomform.projection import Camera, confidence_image, fit_camera, project_source
from loomform.raster import interpolate, rasterize_zbuffer


def make_box(sx=1.0, sy=0.6, sz=0.4, size=192):
    """A box whose six faces each own a cell of a 3x2 texture atlas, each cell a different noisy colour."""
    corners = {  # face: 4 corners counter-clockwise seen from outside
        "+z": [(-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)], "-z": [(1, -1, -1), (-1, -1, -1), (-1, 1, -1), (1, 1, -1)],
        "+x": [(1, -1, 1), (1, -1, -1), (1, 1, -1), (1, 1, 1)], "-x": [(-1, -1, -1), (-1, -1, 1), (-1, 1, 1), (-1, 1, -1)],
        "+y": [(-1, 1, 1), (1, 1, 1), (1, 1, -1), (-1, 1, -1)], "-y": [(-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1)]}
    pos, uv, faces = [], [], []
    rng = np.random.default_rng(5)
    tex = np.zeros((size, size, 3), dtype=np.uint8)
    cell = size // 3
    base_cols = [(220, 40, 40), (40, 200, 60), (50, 70, 230), (230, 210, 40), (200, 60, 200), (40, 210, 210)]
    for i, (name, cs) in enumerate(corners.items()):
        r, c = divmod(i, 3)
        y0, x0 = r * (size // 2), c * cell
        noise = rng.integers(-35, 35, (size // 2, cell, 3))
        tex[y0:y0 + size // 2, x0:x0 + cell] = np.clip(np.array(base_cols[i]) + noise, 0, 255)
        b = len(pos)
        for (x, y, z), (u, v) in zip(cs, [(0.04, 0.96), (0.96, 0.96), (0.96, 0.04), (0.04, 0.04)]):
            pos.append((x * sx / 2, y * sy / 2, z * sz / 2))
            uv.append(((c + u) / 3, (r + 1 - v) / 2))  # v measured from the top in glTF
        faces += [[b, b + 1, b + 2], [b, b + 2, b + 3]]
    return np.array(pos, dtype=np.float32), np.array(faces), np.array(uv, dtype=np.float32), tex


def photo(cam: Camera, p, faces, uv, tex, w=256, h=256):
    x, y, d = cam.project(p)
    fid, bary, _ = rasterize_zbuffer(np.stack([x, y], 1), d, faces, w, h)
    m = fid >= 0
    t = interpolate(uv, faces, fid, bary)[m]
    th, tw = tex.shape[:2]
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[m] = tex[np.clip((t[:, 1] * th).astype(int), 0, th - 1), np.clip((t[:, 0] * tw).astype(int), 0, tw - 1)]
    return img, m


TRUE = Camera(np.radians(35), np.radians(15), 150.0, 128.0, 128.0)


def test_camera_projection_basics():
    cam = Camera(0.0, 0.0, 100.0, 50.0, 60.0)
    x, y, d = cam.project(np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float))
    assert np.allclose(x, [50, 150, 50, 50]) and np.allclose(y, [60, 60, -40, 60])  # +x right, +y up (smaller pixel y)
    assert d[3] < d[0]  # a point toward the viewer is nearer
    # camera looking down from above: the top of the object (+y) points at the viewer
    top = Camera(0.0, np.radians(90), 1.0, 0, 0)
    assert top.to_camera(np.array([[0.0, 1.0, 0.0]]))[0, 2] == pytest.approx(1.0, abs=1e-9)


def test_camera_is_recovered_and_front_is_told_from_back():
    p, f, uv, tex = make_box()
    rgb, mask = photo(TRUE, p, f, uv, tex)
    fit = fit_camera(p, f, mask, rgb, uv, tex)
    assert fit.ok and fit.iou > 0.85
    yaw = np.degrees(fit.camera.yaw) % 360
    assert min(abs(yaw - 35), 360 - abs(yaw - 35)) < 8, fit.candidates  # not 215: the colours settle front vs back
    assert abs(np.degrees(fit.camera.pitch) - 15) < 8
    assert fit.camera.scale == pytest.approx(150, rel=0.08)
    assert abs(fit.camera.cx - 128) < 8 and abs(fit.camera.cy - 128) < 8


def test_silhouette_alone_cannot_tell_front_from_back_but_colour_can():
    p, f, uv, tex = make_box()
    rgb, mask = photo(TRUE, p, f, uv, tex)
    no_colour = fit_camera(p, f, mask)
    assert no_colour.iou > 0.85  # still a good silhouette match, possibly the mirrored view
    with_colour = fit_camera(p, f, mask, rgb, uv, tex)
    assert with_colour.colour_error is not None and with_colour.colour_error < 0.15


def test_a_wrong_silhouette_is_reported_as_a_poor_fit():
    p, f, uv, tex = make_box()
    sliver = np.zeros((256, 256), dtype=bool)
    sliver[10:240, 120:126] = True
    fit = fit_camera(p, f, sliver)
    assert not fit.ok and fit.iou < 0.7


def test_projection_paints_visible_faces_and_leaves_hidden_ones_guessed():
    p, f, uv, truth = make_box()
    rgb, mask = photo(TRUE, p, f, uv, truth)
    generated = np.full_like(truth, 128)  # the "model" only guessed a flat grey everywhere
    proj = project_source(p, f, uv, generated, TRUE, rgb, mask, strength=1.0)
    face_id = np.full(proj.seen.shape, -1)
    from loomform.raster import rasterize_uv
    face_id, _ = rasterize_uv(uv, f, proj.seen.shape[0])
    seen_faces = {int(i) // 2 for i in np.unique(face_id[proj.seen > 0])}
    hidden_faces = set(range(6)) - seen_faces
    assert len(seen_faces) == 3 and len(hidden_faces) == 3  # a corner view of a box shows three faces
    # on the seen faces the painted atlas now looks like the true atlas (not grey)
    sel = (proj.seen > 0.8)
    err = np.abs(proj.texture[sel].astype(float) - truth[sel].astype(float)).mean()
    assert err < 40, err
    assert np.abs(proj.texture[sel].astype(float) - 128).mean() > 30  # it did change
    # hidden-face texels were not touched
    hidden_mask = np.isin(face_id // 2, list(hidden_faces)) & (face_id >= 0)
    assert (proj.texture[hidden_mask] == 128).all() and (proj.seen[hidden_mask] == 0).all()
    s = proj.summary
    assert 0.3 < s["seen_fraction"] < 0.8 and s["guessed_fraction"] == pytest.approx(1 - s["seen_fraction"], abs=1e-3)
    assert s["camera"]["yaw_deg"] == pytest.approx(35, abs=0.5)


def test_confidence_image_marks_seen_green_and_guessed_red():
    p, f, uv, truth = make_box()
    rgb, mask = photo(TRUE, p, f, uv, truth)
    proj = project_source(p, f, uv, np.full_like(truth, 128), TRUE, rgb, mask)
    img = confidence_image(proj)
    seen = proj.seen > 0.9
    guessed = proj.covered & (proj.seen == 0)
    assert (img[seen][:, 1] > 200).all() and (img[guessed][:, 0] == 255).all() and (img[guessed][:, 1] == 0).all()
    assert (img[~proj.covered] == 0).all()


def test_view_with_only_one_face_visible_asks_for_a_back_view():
    p, f, uv, truth = make_box()
    cam = Camera(0.0, 0.0, 150.0, 128.0, 128.0)  # straight on: one face (plus edges) visible
    rgb, mask = photo(cam, p, f, uv, truth)
    proj = project_source(p, f, uv, np.full_like(truth, 128), cam, rgb, mask)
    assert proj.summary["seen_fraction"] < 0.55 and proj.summary["needs_back_view"] is True


def test_dense_meshes_are_fitted_by_vertex_splatting_with_the_same_answer():
    # a 60k-face box-like blob: dense enough to take the fast path
    import loomform.projection as pj
    p, f, uv, tex = make_box()
    # subdivide every triangle 3 times by repeated midpoints so the face count passes DENSE_FACES
    def subdivide(p, f, uv):
        for _ in range(5):
            a, b, c = p[f[:, 0]], p[f[:, 1]], p[f[:, 2]]
            ua, ub, uc = uv[f[:, 0]], uv[f[:, 1]], uv[f[:, 2]]
            m = np.concatenate([(a + b) / 2, (b + c) / 2, (c + a) / 2])
            um = np.concatenate([(ua + ub) / 2, (ub + uc) / 2, (uc + ua) / 2])
            n = len(f)
            base = len(p)
            ab, bc, ca = base + np.arange(n), base + n + np.arange(n), base + 2 * n + np.arange(n)
            p = np.concatenate([p, m]).astype(np.float32)
            uv = np.concatenate([uv, um]).astype(np.float32)
            f = np.concatenate([np.stack([f[:, 0], ab, ca], 1), np.stack([ab, f[:, 1], bc], 1),
                                np.stack([ca, bc, f[:, 2]], 1), np.stack([ab, bc, ca], 1)])
        return p, f, uv
    dp, df, duv = subdivide(p, f, uv)
    assert len(df) > pj.DENSE_FACES
    rgb, mask = photo(TRUE, p, f, uv, tex)
    dense = fit_camera(dp, df, mask)
    exact = fit_camera(p, f, mask)  # the same shape with few faces: drawn as real triangles
    assert dense.ok and dense.iou > 0.8
    assert abs(dense.iou - exact.iou) < 0.06, (dense.iou, exact.iou)  # the shortcut costs almost nothing
