"""Minimal GLB writer used by the fake backend. Writes a textured, unit cube
following glTF 2.0 (binary container). No third-party code."""
import json
import struct

_FACES = [  # (normal, 4 corners CCW seen from outside)
    ((0, 0, 1), [(-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]),
    ((0, 0, -1), [(1, -1, -1), (-1, -1, -1), (-1, 1, -1), (1, 1, -1)]),
    ((1, 0, 0), [(1, -1, 1), (1, -1, -1), (1, 1, -1), (1, 1, 1)]),
    ((-1, 0, 0), [(-1, -1, -1), (-1, -1, 1), (-1, 1, 1), (-1, 1, -1)]),
    ((0, 1, 0), [(-1, 1, 1), (1, 1, 1), (1, 1, -1), (-1, 1, -1)]),
    ((0, -1, 0), [(-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1)]),
]
_UV = [(0, 1), (1, 1), (1, 0), (0, 0)]


def _pad(b: bytes, fill: bytes) -> bytes:
    return b + fill * ((4 - len(b) % 4) % 4)


def build_textured_cube_glb(texture_png: bytes, extras: dict | None = None, size: float = 0.5) -> bytes:
    pos, nor, uv, idx = [], [], [], []
    for fi, (n, corners) in enumerate(_FACES):
        for (x, y, z), t in zip(corners, _UV):
            pos += [x * size, y * size, z * size]
            nor += list(map(float, n))
            uv += list(map(float, t))
        b = fi * 4
        idx += [b, b + 1, b + 2, b, b + 2, b + 3]
    pos_b = struct.pack(f"<{len(pos)}f", *pos)
    nor_b = struct.pack(f"<{len(nor)}f", *nor)
    uv_b = struct.pack(f"<{len(uv)}f", *uv)
    idx_b = struct.pack(f"<{len(idx)}H", *idx)
    parts = [idx_b, pos_b, nor_b, uv_b, texture_png]
    views, offset, blob = [], 0, b""
    for i, part in enumerate(parts):
        padded = _pad(part, b"\x00")
        view = {"buffer": 0, "byteOffset": offset, "byteLength": len(part)}
        if i == 0:
            view["target"] = 34963
        elif i < 4:
            view["target"] = 34962
        views.append(view)
        blob += padded
        offset += len(padded)
    gltf = {
        "asset": {"version": "2.0", "generator": "Loomform fake backend", "extras": extras or {}},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": "loomform_fake_cube"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 1, "NORMAL": 2, "TEXCOORD_0": 3}, "indices": 0, "material": 0}]}],
        "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}, "metallicFactor": 0.0, "roughnessFactor": 0.8}}],
        "textures": [{"source": 0, "sampler": 0}],
        "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}],
        "images": [{"bufferView": 4, "mimeType": "image/png"}],
        "buffers": [{"byteLength": len(blob)}],
        "bufferViews": views,
        "accessors": [
            {"bufferView": 0, "componentType": 5123, "count": len(idx), "type": "SCALAR", "max": [23], "min": [0]},
            {"bufferView": 1, "componentType": 5126, "count": 24, "type": "VEC3", "max": [size] * 3, "min": [-size] * 3},
            {"bufferView": 2, "componentType": 5126, "count": 24, "type": "VEC3"},
            {"bufferView": 3, "componentType": 5126, "count": 24, "type": "VEC2"},
        ],
    }
    js = _pad(json.dumps(gltf, separators=(",", ":"), sort_keys=True).encode(), b" ")
    total = 12 + 8 + len(js) + 8 + len(blob)
    return b"glTF" + struct.pack("<II", 2, total) + struct.pack("<I4s", len(js), b"JSON") + js + struct.pack("<I4s", len(blob), b"BIN\x00") + blob


def read_glb_json(glb: bytes) -> dict:
    """Parse the JSON chunk. Used by tests and the licence passport checks."""
    magic, version, length = struct.unpack("<4sII", glb[:12])
    if magic != b"glTF" or version != 2 or length != len(glb):
        raise ValueError("not a valid GLB 2.0 file")
    clen, ctype = struct.unpack("<I4s", glb[12:20])
    if ctype != b"JSON":
        raise ValueError("first chunk is not JSON")
    return json.loads(glb[20 : 20 + clen])
