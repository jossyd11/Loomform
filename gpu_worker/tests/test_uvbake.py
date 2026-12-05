import numpy as np
import pytest

from gpu_worker.uvbake import dilate, interpolate, rasterize_uv

QUAD_UV = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], dtype=np.float64)
QUAD_F = np.array([[0, 1, 2], [0, 2, 3]])


def test_two_triangles_cover_the_atlas_exactly():
    fid, bary = rasterize_uv(QUAD_UV, QUAD_F, 64)
    assert (fid >= 0).all()
    assert set(np.unique(fid)) == {0, 1}
    assert np.allclose(bary.sum(-1), 1.0, atol=1e-5)
    assert (bary >= -1e-5).all()


def test_interpolating_uv_returns_texel_centres():
    size = 32
    fid, bary = rasterize_uv(QUAD_UV, QUAD_F, size)
    got = interpolate(QUAD_UV, QUAD_F, fid, bary)
    centres = (np.arange(size) + 0.5) / size
    assert np.allclose(got[..., 0], centres[None, :], atol=1e-5)  # u grows with column
    assert np.allclose(got[..., 1], centres[:, None], atol=1e-5)  # v grows with row


def test_single_small_triangle_and_empty_texels():
    uv = np.array([[0.1, 0.1], [0.4, 0.1], [0.1, 0.4]])
    fid, bary = rasterize_uv(uv, np.array([[0, 1, 2]]), 100)
    covered = (fid >= 0).sum()
    expected = 0.5 * 30 * 30  # area in texels
    assert abs(covered - expected) < 0.1 * expected
    assert fid[90, 90] == -1 and fid[20, 20] == 0


def test_large_triangle_uses_the_slow_path_and_matches():
    uv = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0]])
    fid, _ = rasterize_uv(uv, np.array([[0, 1, 2]]), 256)  # span 256 > 48
    assert abs((fid >= 0).sum() - 0.5 * 256 * 256) < 0.02 * 256 * 256


def test_degenerate_and_empty_inputs():
    uv = np.array([[0.2, 0.2], [0.4, 0.4], [0.6, 0.6]])  # collinear
    fid, _ = rasterize_uv(uv, np.array([[0, 1, 2]]), 32)
    assert (fid == -1).all()
    fid, _ = rasterize_uv(uv, np.zeros((0, 3), dtype=int), 16)
    assert fid.shape == (16, 16)


def test_triangles_off_the_atlas_edge_are_clipped_not_crashing():
    uv = np.array([[-0.5, -0.5], [1.5, -0.5], [-0.5, 1.5]])  # hypotenuse is u + v = 1
    fid, _ = rasterize_uv(uv, np.array([[0, 1, 2]]), 32)
    assert abs((fid >= 0).sum() - 0.5 * 32 * 32) < 0.1 * 32 * 32


def test_overlap_higher_face_index_wins():
    uv = np.array([[0, 0], [1, 0], [0, 1], [0, 0], [1, 0], [0, 1]], dtype=float)
    fid, _ = rasterize_uv(uv, np.array([[0, 1, 2], [3, 4, 5]]), 16)
    assert set(np.unique(fid[fid >= 0])) == {1}


def test_many_random_faces_agree_with_a_brute_force_reference():
    rng = np.random.default_rng(3)
    n, size = 40, 48
    uv = rng.random((n * 3, 2)) * 0.9 + 0.05
    faces = np.arange(n * 3).reshape(n, 3)
    fid, bary = rasterize_uv(uv, faces, size)
    ref = np.full((size, size), -1)
    P = uv * size
    for r in range(size):
        for c in range(size):
            cx, cy = c + 0.5, r + 0.5
            for f in range(n):
                (xa, ya), (xb, yb), (xc, yc) = P[faces[f]]
                area = (xb - xa) * (yc - ya) - (xc - xa) * (yb - ya)
                if abs(area) < 1e-6:
                    continue
                w1 = ((cx - xa) * (yc - ya) - (xc - xa) * (cy - ya)) / area
                w2 = ((xb - xa) * (cy - ya) - (cx - xa) * (yb - ya)) / area
                if min(1 - w1 - w2, w1, w2) >= -1e-6:
                    ref[r, c] = f
    assert (fid == ref).mean() > 0.999  # tolerate edge ties from float rounding


def test_dilate_fills_empty_texels_next_to_covered_ones():
    img = np.zeros((8, 8, 3), dtype=np.uint8)
    mask = np.zeros((8, 8), dtype=bool)
    img[3:5, 3:5] = (200, 100, 50)
    mask[3:5, 3:5] = True
    out = dilate(img, mask, iterations=2)
    assert tuple(out[2, 2]) == (200, 100, 50) and tuple(out[1, 1]) == (200, 100, 50)
    assert tuple(out[0, 0]) == (0, 0, 0)  # too far for 2 iterations
    assert tuple(dilate(img, mask, iterations=20)[0, 0]) == (200, 100, 50)


def test_dilate_does_not_wrap_around_the_atlas_edge():
    img = np.zeros((8, 8, 1), dtype=np.uint8)
    mask = np.zeros((8, 8), dtype=bool)
    img[0, 0] = 255
    mask[0, 0] = True
    out = dilate(img, mask, iterations=1)
    assert out[7, 7, 0] == 0 and out[0, 7, 0] == 0 and out[7, 0, 0] == 0 and out[1, 1, 0] == 255


def test_performance_100k_faces_4k_atlas():
    import time
    rng = np.random.default_rng(1)
    g = 320
    xs, ys = np.meshgrid(np.arange(g), np.arange(g))
    base = np.stack([xs, ys], -1).reshape(-1, 2) / g
    d = 1.0 / g
    uv, faces = [], []
    for i, (u, v) in enumerate(base):
        uv += [[u, v], [u + d, v], [u, v + d], [u + d, v], [u + d, v + d], [u, v + d]]
        faces += [[6 * i, 6 * i + 1, 6 * i + 2], [6 * i + 3, 6 * i + 4, 6 * i + 5]]
    t = time.time()
    fid, _ = rasterize_uv(np.array(uv), np.array(faces), 2048)
    elapsed = time.time() - t
    assert (fid >= 0).mean() > 0.99
    assert elapsed < 30, f"rasteriser too slow: {elapsed:.1f}s for {len(faces)} faces"


from gpu_worker.uvbake import rasterize_zbuffer  # noqa: E402


def test_zbuffer_nearer_triangle_wins_regardless_of_index_order():
    # two overlapping triangles at different depths: the nearer one must show, whichever comes first
    xy = np.array([[0, 0], [20, 0], [0, 20]] * 2, dtype=float)
    for far_first in (True, False):
        z = np.array([5, 5, 5, 1, 1, 1], dtype=float) if far_first else np.array([1, 1, 1, 5, 5, 5], dtype=float)
        fid, bary, depth = rasterize_zbuffer(xy, z, np.array([[0, 1, 2], [3, 4, 5]]), 24, 24)
        near = 1 if far_first else 0
        assert (fid[fid >= 0] == near).all() and np.allclose(depth[fid >= 0], 1.0)
    assert np.isinf(depth[23, 23]) and fid[23, 23] == -1


def test_zbuffer_interpolates_depth_across_a_slanted_triangle():
    xy = np.array([[0, 0], [32, 0], [0, 32]], dtype=float)
    z = np.array([0.0, 32.0, 0.0])  # depth equals x
    fid, bary, depth = rasterize_zbuffer(xy, z, np.array([[0, 1, 2]]), 32, 32)
    cols = np.arange(32) + 0.5
    assert np.allclose(depth[2, 2:20], cols[2:20], atol=1e-3)


def test_zbuffer_is_deterministic_with_many_overlapping_triangles():
    rng = np.random.default_rng(7)
    n = 300
    xy = rng.random((n * 3, 2)) * 60
    z = np.repeat(rng.random(n) * 10, 3) + rng.random(n * 3) * 0.01
    faces = np.arange(n * 3).reshape(n, 3)
    a = rasterize_zbuffer(xy, z, faces, 64, 64)
    b = rasterize_zbuffer(xy, z, faces[::-1].copy(), 64, 64)  # same triangles, opposite order
    assert np.allclose(a[2][np.isfinite(a[2])], b[2][np.isfinite(b[2])], atol=1e-3)  # same depth image
