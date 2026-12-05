import numpy as np
import pytest

from loomform import colliders


def sphere_points(n=2000, r=1.0, seed=1):
    rng = np.random.default_rng(seed)
    v = rng.normal(size=(n, 3))
    return v / np.linalg.norm(v, axis=1, keepdims=True) * r


def l_shape(n=4000, seed=2):
    """An L made of two slabs: a single hull fills the notch, several hulls do not."""
    rng = np.random.default_rng(seed)
    a = rng.random((n, 3)) * [3, 1, 1]
    b = rng.random((n, 3)) * [1, 3, 1]
    return np.vstack([a, b])


def test_hull_of_a_sphere_has_about_the_right_volume_and_outward_faces():
    v, f, vol = colliders.convex_hull(sphere_points())
    assert vol == pytest.approx(4 / 3 * np.pi, rel=0.1)
    assert len(v) <= colliders.MAX_HULL_VERTICES
    t = v[f]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    assert (np.einsum("ij,ij->i", n, t.mean(1)) > 0).all()  # every triangle winds outward


def test_hull_needs_enough_points():
    with pytest.raises(ValueError):
        colliders.convex_hull(np.zeros((3, 3)))


def test_oriented_box_of_a_rotated_slab():
    rng = np.random.default_rng(3)
    pts = rng.random((3000, 3)) * [4, 1, 0.5]
    theta = np.radians(30)
    rot = np.array([[np.cos(theta), -np.sin(theta), 0], [np.sin(theta), np.cos(theta), 0], [0, 0, 1]])
    box = colliders.oriented_box(pts @ rot.T)
    assert sorted(np.array(box["half_extents"]) * 2) == pytest.approx([0.5, 1.0, 4.0], rel=0.05)


def test_box_mesh_is_closed_and_outward():
    v, f = colliders.box_mesh(colliders.oriented_box(l_shape()))
    assert len(v) == 8 and len(f) == 12
    t = v[f]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    assert (np.einsum("ij,ij->i", n, t.mean(1) - v.mean(0)) > 0).all()


def test_decomposition_fits_a_concave_shape_tighter_than_one_hull():
    pts = l_shape()
    one = colliders.build(pts, "hull")
    many = colliders.build(pts, "decomposed", parts=6)
    assert len(many["shapes"]) >= 2
    true_volume = 3 + 3 - 1  # two 3x1x1 slabs overlapping in a unit cube
    assert sum(s["volume"] for s in many["shapes"]) < one["shapes"][0]["volume"]  # less empty space inside the shapes
    assert sum(s["volume"] for s in many["shapes"]) > true_volume * 0.8


def test_build_validates_kind_and_serialises():
    r = colliders.build(sphere_points(500), "box")
    assert len(r["shapes"]) == 1
    with pytest.raises(ValueError):
        colliders.build(sphere_points(100), "mystery")
    j = colliders.to_json(colliders.build(sphere_points(500), "decomposed", 4))
    assert j["kind"] == "decomposed" and all("faces" in s for s in j["shapes"])
    import json
    json.dumps(j)


def test_clustering_is_deterministic():
    a = colliders.cluster(l_shape(), 4)
    b = colliders.cluster(l_shape(), 4)
    assert len(a) == len(b) and all(np.array_equal(x, y) for x, y in zip(a, b))
