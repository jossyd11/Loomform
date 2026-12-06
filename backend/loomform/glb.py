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


# ---------------------------------------------------------------------------
# General PBR mesh writer and validator (Phase 1)
# ---------------------------------------------------------------------------
from array import array  # noqa: E402


def _minmax(buf: bytes, comps: int) -> tuple[list[float], list[float]]:
    a = array("f")
    a.frombytes(buf)
    if len(a) == 0 or len(a) % comps:
        raise ValueError("bad float buffer")
    cols = [a[i::comps] for i in range(comps)]
    return [min(c) for c in cols], [max(c) for c in cols]


def build_pbr_glb(positions: bytes, normals: bytes, uvs: bytes, indices: bytes,
                  base_color_png: bytes, metallic_roughness_png: bytes | None = None,
                  extras: dict | None = None, double_sided: bool = False, generator: str = "Loomform",
                  base_color_mime: str = "image/png", metallic_roughness_mime: str = "image/png") -> bytes:
    """Write a single-mesh GLB with a metallic-roughness PBR material.

    positions, normals: little-endian float32 xyz triples. uvs: float32 uv pairs.
    indices: little-endian uint32 triangle indices. Textures are PNG bytes.
    glTF packs roughness in G and metallic in B of metallicRoughnessTexture."""
    n = len(positions) // 12
    if len(positions) % 12 or len(normals) != len(positions) or len(uvs) != n * 8:
        raise ValueError("attribute buffers do not agree on vertex count")
    if len(indices) % 12 or not indices:
        raise ValueError("indices must be a non-empty multiple of 3 uint32")
    idx = array("I")
    idx.frombytes(indices)
    if max(idx) >= n:
        raise ValueError("index out of range")
    pmin, pmax = _minmax(positions, 3)
    parts = [(indices, 34963), (positions, 34962), (normals, 34962), (uvs, 34962), (base_color_png, None)]
    if metallic_roughness_png:
        parts.append((metallic_roughness_png, None))
    views, blob = [], b""
    for data, target in parts:
        view = {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)}
        if target:
            view["target"] = target
        views.append(view)
        blob += _pad(data, b"\x00")
    pbr = {"baseColorTexture": {"index": 0}, "metallicFactor": 1.0 if metallic_roughness_png else 0.0, "roughnessFactor": 1.0 if metallic_roughness_png else 0.8}
    textures = [{"source": 0, "sampler": 0}]
    images = [{"bufferView": 4, "mimeType": base_color_mime}]
    if metallic_roughness_png:
        pbr["metallicRoughnessTexture"] = {"index": 1}
        textures.append({"source": 1, "sampler": 0})
        images.append({"bufferView": 5, "mimeType": metallic_roughness_mime})
    gltf = {
        "asset": {"version": "2.0", "generator": generator, "extras": extras or {}},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": "loomform_mesh"}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 1, "NORMAL": 2, "TEXCOORD_0": 3}, "indices": 0, "material": 0}]}],
        "materials": [{"pbrMetallicRoughness": pbr, "doubleSided": double_sided}],
        "textures": textures,
        "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 33071, "wrapT": 33071}],
        "images": images,
        "buffers": [{"byteLength": len(blob)}],
        "bufferViews": views,
        "accessors": [
            {"bufferView": 0, "componentType": 5125, "count": len(idx), "type": "SCALAR"},
            {"bufferView": 1, "componentType": 5126, "count": n, "type": "VEC3", "min": pmin, "max": pmax},
            {"bufferView": 2, "componentType": 5126, "count": n, "type": "VEC3"},
            {"bufferView": 3, "componentType": 5126, "count": n, "type": "VEC2"},
        ],
    }
    js = _pad(json.dumps(gltf, separators=(",", ":"), sort_keys=True).encode(), b" ")
    total = 12 + 8 + len(js) + 8 + len(blob)
    return (b"glTF" + struct.pack("<II", 2, total) + struct.pack("<I4s", len(js), b"JSON") + js
            + struct.pack("<I4s", len(blob), b"BIN\x00") + blob)


_COMPONENT_SIZE = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
_TYPE_COUNT = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def validate_glb(glb: bytes, max_bytes: int, max_faces: int | None = None) -> dict:
    """Structural check of a GLB that came from outside (a GPU worker).
    Raises ValueError on anything wrong. Returns {"vertices", "faces", "textures"}.
    This is not a full glTF validator: it protects the API and viewer from garbage."""
    if len(glb) > max_bytes:
        raise ValueError("GLB is larger than the allowed size")
    if len(glb) < 28:
        raise ValueError("GLB is too short")
    doc = read_glb_json(glb)  # header, version, declared length, first chunk is JSON
    if doc.get("asset", {}).get("version") != "2.0":
        raise ValueError("not glTF 2.0")
    clen = struct.unpack("<I", glb[12:16])[0]
    off = 20 + clen
    bin_len = 0
    if off + 8 <= len(glb):
        bin_len, ctype = struct.unpack("<I4s", glb[off : off + 8])
        if ctype != b"BIN\x00" or off + 8 + bin_len > len(glb):
            raise ValueError("bad binary chunk")
    views, accessors = doc.get("bufferViews", []), doc.get("accessors", [])
    for v in views:
        if v.get("byteOffset", 0) + v["byteLength"] > bin_len:
            raise ValueError("buffer view outside the binary chunk")
    for a in accessors:
        v = views[a["bufferView"]]
        need = a["count"] * _COMPONENT_SIZE[a["componentType"]] * _TYPE_COUNT[a["type"]]
        if need > v["byteLength"]:
            raise ValueError("accessor larger than its buffer view")
    vertices = faces = 0
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            if prim.get("mode", 4) != 4:
                raise ValueError("only triangle lists are accepted")
            vertices += accessors[prim["attributes"]["POSITION"]]["count"]
            faces += accessors[prim["indices"]]["count"] // 3 if "indices" in prim else accessors[prim["attributes"]["POSITION"]]["count"] // 3
    if vertices == 0 or faces == 0:
        raise ValueError("GLB has no geometry")
    if max_faces and faces > max_faces:
        raise ValueError(f"GLB has {faces} faces, more than the allowed {max_faces}")
    return {"vertices": vertices, "faces": faces, "textures": len(doc.get("textures", []))}


def build_plain_meshes_glb(meshes: list[tuple[str, bytes, bytes]], extras: dict | None = None,
                           generator: str = "Loomform") -> bytes:
    """A GLB with one untextured mesh node per entry, in the order given. Each entry is
    (node name, float32 xyz bytes, uint32 triangle index bytes). Used for collision shapes."""
    if not meshes:
        raise ValueError("no meshes")
    blob, views, accessors, nodes, mesh_defs = b"", [], [], [], []
    for name, positions, indices in meshes:
        n = len(positions) // 12
        idx = array("I")
        idx.frombytes(indices)
        if len(positions) % 12 or not idx or len(indices) % 12 or max(idx) >= n:
            raise ValueError(f"bad geometry for {name}")
        pmin, pmax = _minmax(positions, 3)
        iv = len(views)
        for data, target in ((indices, 34963), (positions, 34962)):
            views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data), "target": target})
            blob += _pad(data, b"\x00")
        a = len(accessors)
        accessors.append({"bufferView": iv, "componentType": 5125, "count": len(idx), "type": "SCALAR"})
        accessors.append({"bufferView": iv + 1, "componentType": 5126, "count": n, "type": "VEC3", "min": pmin, "max": pmax})
        mesh_defs.append({"name": name, "primitives": [{"attributes": {"POSITION": a + 1}, "indices": a, "mode": 4}]})
        nodes.append({"name": name, "mesh": len(mesh_defs) - 1})
    gltf = {"asset": {"version": "2.0", "generator": generator, "extras": extras or {}}, "scene": 0,
            "scenes": [{"nodes": list(range(len(nodes)))}], "nodes": nodes, "meshes": mesh_defs,
            "buffers": [{"byteLength": len(blob)}], "bufferViews": views, "accessors": accessors}
    js = _pad(json.dumps(gltf, separators=(",", ":"), sort_keys=True).encode(), b" ")
    total = 12 + 8 + len(js) + 8 + len(blob)
    return (b"glTF" + struct.pack("<II", 2, total) + struct.pack("<I4s", len(js), b"JSON") + js
            + struct.pack("<I4s", len(blob), b"BIN\x00") + blob)
