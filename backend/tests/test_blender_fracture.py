import json

import numpy as np
import pytest

from blender_env import blender_cmd
from loomform import blender
from loomform.glb import validate_glb
from test_blender_geometry import png

pytestmark = pytest.mark.skipif(blender_cmd() is None, reason="no Blender available (set LOOMFORM_TEST_BLENDER_CMD)")


@pytest.fixture
def settings(settings):
    settings.blender_cmd = blender_cmd()
    return settings


def box_glb(sx=1.0, sy=2.0, sz=1.0, n=6):
    """A subdivided box (so cuts have triangles to cut) with UVs and a texture."""
    from loomform.glb import build_pbr_glb
    pos, nor, uv, idx = [], [], [], []
    faces = [((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (-1, 0, 0), (0, 1, 0)), ((1, 0, 0), (0, 0, -1), (0, 1, 0)),
             ((-1, 0, 0), (0, 0, 1), (0, 1, 0)), ((0, 1, 0), (1, 0, 0), (0, 0, -1)), ((0, -1, 0), (1, 0, 0), (0, 0, 1))]
    for normal, u_axis, v_axis in faces:
        base = len(pos)
        for i in range(n + 1):
            for j in range(n + 1):
                u, v = i / n * 2 - 1, j / n * 2 - 1
                p = np.array(normal) + u * np.array(u_axis) + v * np.array(v_axis)
                pos.append(p * [sx / 2, sy / 2, sz / 2]); nor.append(normal); uv.append((i / n, j / n))
        for i in range(n):
            for j in range(n):
                a = base + i * (n + 1) + j
                idx += [[a, a + 1, a + n + 2], [a, a + n + 2, a + n + 1]]
    pos, nor, uv, idx = (np.array(x, dtype=t) for x, t in ((pos, "<f4"), (nor, "<f4"), (uv, "<f4"), (idx, "<u4")))
    # make every triangle wind outward
    t = pos[idx]
    flip = np.einsum("ij,ij->i", np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), t.mean(1)) < 0
    idx[flip] = idx[flip][:, [0, 2, 1]]
    return build_pbr_glb(pos.tobytes(), nor.tobytes(), uv.tobytes(), idx.tobytes(), png((160, 110, 60)), None)


def run(settings, tmp_path, glb, pieces=6, seed=1):
    (tmp_path / "in.glb").write_bytes(glb)
    return blender.run_script(settings, "fracture.py", ["--in", str(tmp_path / "in.glb"), "--out", str(tmp_path / "o"),
                                                        "--pieces", str(pieces), "--seed", str(seed)])


def test_a_box_breaks_into_closed_pieces_whose_volumes_add_up(settings, tmp_path):
    res = run(settings, tmp_path, box_glb())
    parts = res["parts"]
    assert 4 <= len(parts) <= 6 and res["watertight"] is True
    assert all(p["closed"] for p in parts)
    assert sum(p["volume"] for p in parts) == pytest.approx(1.0 * 2.0 * 1.0, rel=0.03)  # the pieces fill the box
    for p in parts:
        c = np.array(p["com"])
        assert (c >= np.array([-0.51, -1.01, -0.51])).all() and (c <= np.array([0.51, 1.01, 0.51])).all()
        assert p["cut_area"] > 0
    assert res["joints"] and all(j["area"] > 1e-4 for j in res["joints"])
    # every piece is connected to at least one neighbour
    linked = {j["a"] for j in res["joints"]} | {j["b"] for j in res["joints"]}
    assert linked == set(range(len(parts)))
    glb = (tmp_path / "o" / "pieces.glb").read_bytes()
    validate_glb(glb, 10**8)
    doc = json.loads(glb[20:20 + int.from_bytes(glb[12:16], "little")])
    assert len(doc["nodes"]) == len(parts) and all(n["name"].startswith("part_") for n in doc["nodes"])
    npz = np.load(tmp_path / "o" / "parts.npz")
    assert len([k for k in npz.files if k.startswith("v")]) == len(parts)


def test_joint_areas_match_the_geometry(settings, tmp_path):
    res = run(settings, tmp_path, box_glb(1, 1, 1), pieces=2)
    assert len(res["parts"]) == 2 and len(res["joints"]) == 1
    # two pieces of a unit cube cut by one plane: the cut is a plane through the cube, area between 1 (face-on) and sqrt(3)
    assert 0.95 <= res["joints"][0]["area"] <= 1.75
    n = np.array(res["joints"][0]["normal"])
    assert abs(np.linalg.norm(n) - 1) < 1e-6


def test_the_same_seed_gives_the_same_pieces_and_a_different_seed_does_not(settings, tmp_path):
    a = run(settings, tmp_path, box_glb(), seed=3)
    b = run(settings, tmp_path, box_glb(), seed=3)
    c = run(settings, tmp_path, box_glb(), seed=4)
    vol = lambda r: sorted(round(p["volume"], 6) for p in r["parts"])
    assert vol(a) == vol(b) and vol(a) != vol(c)


def test_an_open_surface_is_refused(settings, tmp_path):
    from loomform.glb import build_pbr_glb
    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype="<f4")
    glb = build_pbr_glb(v.tobytes(), np.tile(np.array([[0, 0, 1]], "<f4"), (4, 1)).tobytes(), np.array([[0, 0], [1, 0], [1, 1], [0, 1]], "<f4").tobytes(),
                        np.array([0, 1, 2, 0, 2, 3], "<u4").tobytes(), png((9, 9, 9)))
    with pytest.raises(blender.BlenderFailed, match="closed solid"):
        run(settings, tmp_path, glb)


def test_a_model_in_other_units_fractures_the_same_way(settings, tmp_path):
    """The tolerances are relative: a box 1000 times bigger gives the same pieces and joints."""
    small = run(settings, tmp_path / "a", box_glb(1, 2, 1), pieces=4, seed=2) if (tmp_path / "a").mkdir() is None else None
    (tmp_path / "b").mkdir()
    big = run(settings, tmp_path / "b", box_glb(1000, 2000, 1000), pieces=4, seed=2)
    assert len(small["parts"]) == len(big["parts"]) and len(small["joints"]) == len(big["joints"])
    assert sum(p["volume"] for p in big["parts"]) == pytest.approx(1000 ** 3 * 2, rel=0.03)
