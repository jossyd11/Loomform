import io
import json

import numpy as np
import pytest
from PIL import Image

from blender_env import blender_cmd
from loomform import blender
from loomform.glb import build_pbr_glb, validate_glb
from loomform.gltf_io import read_glb_mesh

pytestmark = pytest.mark.skipif(blender_cmd() is None, reason="no Blender available (set LOOMFORM_TEST_BLENDER_CMD)")


def png(color, size=64):
    b = io.BytesIO()
    Image.new("RGB", (size, size), color).save(b, format="PNG")
    return b.getvalue()


def sphere_glb(rings=100, segments=200):
    v, u = np.linspace(0, 1, rings + 1), np.linspace(0, 1, segments + 1)
    uu, vv = np.meshgrid(u, v)
    th, ph = uu * 2 * np.pi, vv * np.pi
    x, y, z = np.sin(ph) * np.cos(th), np.cos(ph), np.sin(ph) * np.sin(th)
    pos = (np.stack([x, y, z], -1).reshape(-1, 3) * 0.5).astype("<f4")
    nor = np.stack([x, y, z], -1).reshape(-1, 3).astype("<f4")
    uv = np.stack([uu, vv], -1).reshape(-1, 2).astype("<f4")
    idx = []
    for r in range(rings):
        a = np.arange(segments) + r * (segments + 1)
        b = a + segments + 1
        idx.append(np.stack([a, b, a + 1], 1))
        idx.append(np.stack([a + 1, b, b + 1], 1))
    idx = np.concatenate(idx).astype("<u4")
    return build_pbr_glb(pos.tobytes(), nor.tobytes(), uv.tobytes(), idx.tobytes(), png((200, 50, 50)), png((0, 128, 0))), len(idx)


@pytest.fixture
def settings(settings):
    settings.blender_cmd = blender_cmd()
    return settings


def test_finish_geometry_makes_three_lods_that_keep_uvs(settings, tmp_path):
    glb, faces = sphere_glb()
    assert faces == 40000
    (tmp_path / "in.glb").write_bytes(glb)
    res = blender.run_script(settings, "finish_geometry.py",
                             ["--in", str(tmp_path / "in.glb"), "--out", str(tmp_path / "out"), "--lod0", "20000", "--lod1", "5000", "--lod2", "1200"])
    assert 39000 <= res["faces_in"] <= 40000  # the sphere's degenerate pole triangles are dropped on import
    lods = res["lods"]
    assert 17000 <= lods["lod0"]["faces"] <= 20500 and 4000 <= lods["lod1"]["faces"] <= 5200 and 1000 <= lods["lod2"]["faces"] <= 1300
    for name in ("lod0", "lod1", "lod2"):
        data = (tmp_path / "out" / f"{name}.glb").read_bytes()
        validate_glb(data, 10**8)
        m = read_glb_mesh(data)
        assert m.uvs is not None and m.uvs.min() >= -1e-4 and m.uvs.max() <= 1 + 1e-4
        assert len(m.faces) == lods[name]["faces"] or abs(len(m.faces) - lods[name]["faces"]) < 5
        assert np.abs(np.linalg.norm(m.positions, axis=1).mean() - 0.5) < 0.02  # still a sphere of radius 0.5


def test_missing_uv_and_missing_file_are_reported_clearly(settings, tmp_path):
    from loomform.glb import build_plain_meshes_glb
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], dtype="<f4")
    (tmp_path / "nouv.glb").write_bytes(build_plain_meshes_glb([("t", v.tobytes(), np.array([0, 1, 2], dtype="<u4").tobytes())]))
    with pytest.raises(blender.BlenderFailed, match="UV"):
        blender.run_script(settings, "finish_geometry.py", ["--in", str(tmp_path / "nouv.glb"), "--out", str(tmp_path / "o")])
    with pytest.raises(blender.BlenderFailed):
        blender.run_script(settings, "finish_geometry.py", ["--in", str(tmp_path / "missing.glb"), "--out", str(tmp_path / "o2")])


def test_unknown_script_and_unconfigured_blender(settings):
    with pytest.raises(blender.BlenderFailed):
        blender.run_script(settings, "../etc/passwd", [])
    settings.blender_cmd = ""
    with pytest.raises(blender.BlenderUnavailable):
        blender.run_script(settings, "finish_geometry.py", [])
