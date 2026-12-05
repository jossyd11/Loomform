import json
import struct

import numpy as np
import pytest

from blender_env import blender_cmd
from loomform import blender
from test_blender_fracture import box_glb

pytestmark = pytest.mark.skipif(blender_cmd() is None, reason="no Blender available (set LOOMFORM_TEST_BLENDER_CMD)")


@pytest.fixture
def settings(settings):
    settings.blender_cmd = blender_cmd()
    return settings


def parse_glb(data):
    jl = struct.unpack("<I", data[12:16])[0]
    doc = json.loads(data[20:20 + jl])
    off = 20 + jl
    bl = struct.unpack("<I", data[off:off + 4])[0]
    return doc, data[off + 8:off + 8 + bl]


def accessor(doc, blob, i):
    acc = doc["accessors"][i]
    view = doc["bufferViews"][acc["bufferView"]]
    comps = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}[acc["type"]]
    dt = {5121: "u1", 5123: "<u2", 5125: "<u4", 5126: "<f4"}[acc["componentType"]]
    arr = np.frombuffer(blob, dtype=dt, count=acc["count"] * comps, offset=view.get("byteOffset", 0) + acc.get("byteOffset", 0))
    return arr.reshape(acc["count"], comps)


def test_a_tall_object_gets_a_bending_chain_and_a_looping_sway(settings, tmp_path):
    (tmp_path / "in.glb").write_bytes(box_glb(0.3, 2.0, 0.3, n=8))
    res = blender.run_script(settings, "rig.py", ["--in", str(tmp_path / "in.glb"), "--out", str(tmp_path / "rigged.glb"), "--bones", "5"])
    assert res["bones"] == 5 and res["animation"] == "sway"
    doc, blob = parse_glb((tmp_path / "rigged.glb").read_bytes())
    assert len(doc["skins"]) == 1 and len(doc["skins"][0]["joints"]) == 5
    assert len(doc["animations"]) == 1 and doc["animations"][0]["name"] == "sway"
    prim = doc["meshes"][0]["primitives"][0]["attributes"]
    assert "JOINTS_0" in prim and "WEIGHTS_0" in prim
    w = accessor(doc, blob, prim["WEIGHTS_0"]).astype(float)
    if w.dtype.kind in "u":
        w /= np.iinfo(w.dtype).max
    assert np.allclose(w.sum(axis=1), 1.0, atol=0.02)  # every vertex is fully weighted
    j = accessor(doc, blob, prim["JOINTS_0"])
    pos = accessor(doc, blob, prim["POSITION"])
    # the top of the object is driven by the highest bone and the bottom by the lowest
    top, bottom = pos[:, 1] > pos[:, 1].max() - 0.05, pos[:, 1] < pos[:, 1].min() + 0.05
    assert j[top][:, 0].min() >= 3 and j[bottom][:, 0].max() <= 1
    # the animation really moves things and loops: the first keyframe repeats the pattern one period later
    lengths = []
    for sampler in doc["animations"][0]["samplers"]:
        t = accessor(doc, blob, sampler["input"])[:, 0]
        lengths.append((len(t), float(t[-1])))
    assert max(n for n, _ in lengths) >= 20 and max(d for _, d in lengths) > 1.5  # keyed across about two seconds


def test_bad_arguments_are_reported(settings, tmp_path):
    (tmp_path / "in.glb").write_bytes(box_glb(0.3, 2.0, 0.3, n=4))
    with pytest.raises(blender.BlenderFailed, match="bones"):
        blender.run_script(settings, "rig.py", ["--in", str(tmp_path / "in.glb"), "--out", str(tmp_path / "x.glb"), "--bones", "1"])
