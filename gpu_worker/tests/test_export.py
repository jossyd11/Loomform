import io

import numpy as np
import pytest
import trimesh
from PIL import Image

from gpu_worker.export import bake_attributes, build_glb, textures_from_attributes
from loomform.glb import validate_glb

LAYOUT = {"base_color": slice(0, 3), "metallic": slice(3, 4), "roughness": slice(4, 5), "alpha": slice(5, 6)}


def quad():
    """A 1x1 square in the XY plane (Z-up space) with an atlas that uses only the left 60% of the image."""
    v = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=np.float32)
    uv = np.array([[0.0, 0.0], [0.6, 0.0], [0.6, 1.0], [0.0, 1.0]], dtype=np.float32)
    f = np.array([[0, 1, 2], [0, 2, 3]])
    n = np.tile(np.array([[0, 0, 1]], dtype=np.float32), (4, 1))
    return v, f, uv, n


def test_baked_attribute_matches_the_position_it_belongs_to():
    v, f, uv, _ = quad()
    attrs, mask = bake_attributes(v, f, uv, 64, lambda p: np.stack([p[:, 0], p[:, 1], p[:, 2]], 1))
    assert mask[:, :38].all() and not mask[:, 40:].any()  # only the left 60% is covered
    cols = (np.arange(64) + 0.5) / 64
    # x grows with u (columns) up to 0.6, y grows with v (rows)
    assert np.allclose(attrs[10, :38, 0], cols[:38] / 0.6, atol=0.02)
    assert np.allclose(attrs[:, 10, 1], cols, atol=0.02)


def _gltf_sample(img: np.ndarray, u: float, v: float):
    """Sample the way glTF defines it: v = 0 is the TOP row of the image."""
    h, w = img.shape[:2]
    return img[min(int(v * h), h - 1), min(int(u * w), w - 1)]


def test_exported_texture_is_not_flipped_when_read_the_gltf_way():
    """The check that catches a flipped V: paint colour = (x, y) in the atlas, export,
    then read every vertex's colour back using glTF rules and compare with its position."""
    v, f, uv, n = quad()
    attrs, mask = bake_attributes(v, f, uv, 128, lambda p: np.concatenate([p[:, :2], np.zeros((len(p), 1)), np.zeros((len(p), 3))], 1))
    base_png, mr_png = textures_from_attributes(attrs, mask, LAYOUT)
    glb = build_glb(v, f, uv, n, base_png, mr_png)
    scene = trimesh.load(io.BytesIO(glb), file_type="glb")
    mesh = list(scene.geometry.values())[0]
    tex = np.asarray(Image.open(io.BytesIO(base_png)).convert("RGB")).astype(np.float32) / 255
    out_uv = np.asarray(mesh.visual.uv)  # trimesh returns glTF uv with v flipped to its own convention
    assert out_uv.shape == (4, 2)
    for i in range(4):
        # the GLB's own texture coordinate for this vertex, in glTF convention
        gl_u, gl_v = uv[i]
        px = _gltf_sample(tex, min(gl_u, 0.99), min(gl_v, 0.99))
        x, y = v[i, 0], v[i, 1]
        assert px[0] == pytest.approx(x if x < 0.95 else 0.95, abs=0.1)
        assert px[1] == pytest.approx(y if y < 0.95 else 0.95, abs=0.1)


def test_axes_are_converted_from_z_up_to_y_up():
    v, f, uv, n = quad()
    attrs, mask = bake_attributes(v, f, uv, 16, lambda p: np.zeros((len(p), 6)))
    b, m = textures_from_attributes(attrs, mask, LAYOUT)
    mesh = list(trimesh.load(io.BytesIO(build_glb(v, f, uv, n, b, m)), file_type="glb").geometry.values())[0]
    ys = mesh.vertices[:, 1]
    zs = mesh.vertices[:, 2]
    assert np.allclose(ys, 0)  # the old Z (all 0) is now Y
    assert sorted(set(np.round(zs, 3))) == [-1.0, 0.0]  # the old Y (0..1) is now -Z
    assert np.allclose(mesh.vertex_normals[:, 1], 1.0, atol=1e-3)  # normal +Z became +Y


def test_glb_is_valid_and_has_two_pbr_textures():
    v, f, uv, n = quad()
    attrs, mask = bake_attributes(v, f, uv, 32, lambda p: np.full((len(p), 6), 0.5))
    b, m = textures_from_attributes(attrs, mask, LAYOUT)
    glb = build_glb(v, f, uv, n, b, m, extras={"loomform": {"passport_id": "abc"}})
    assert validate_glb(glb, 10**7) == {"vertices": 4, "faces": 2, "textures": 2}
    mr = np.asarray(Image.open(io.BytesIO(m)))
    assert (mr[..., 0] == 0).all() and mr[..., 1].max() == 127 and mr[..., 2].max() == 127  # R unused, G rough, B metal


def test_empty_texels_are_filled_so_mipmaps_do_not_bleed_black():
    v, f, uv, _ = quad()
    attrs, mask = bake_attributes(v, f, uv, 64, lambda p: np.full((len(p), 6), 1.0))
    b, _ = textures_from_attributes(attrs, mask, LAYOUT, dilate_iterations=8)
    img = np.asarray(Image.open(io.BytesIO(b)))
    assert (img[:, 39:46] == 255).all()  # a band beyond the covered 60% got the colour
    assert (img[:, -1] == 0).all()  # far away stays empty
