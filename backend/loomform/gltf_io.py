"""A small glTF/GLB reader for the meshes Loomform makes and handles. It reads triangle
meshes with positions, normals, one UV set and embedded PNG/JPEG textures. It refuses
anything it does not understand (quantised data, sparse accessors, external files)."""
import io
import json
import struct
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from .glb import read_glb_json

_DTYPE = {5120: "i1", 5121: "u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


@dataclass
class MeshData:
    positions: np.ndarray  # (V, 3) float32
    faces: np.ndarray  # (F, 3) int64
    normals: np.ndarray | None = None  # (V, 3)
    uvs: np.ndarray | None = None  # (V, 2) glTF convention (v = 0 is the top of the image)
    base_color: Image.Image | None = None
    metallic_roughness: Image.Image | None = None
    extras: dict = field(default_factory=dict)


def _bin_chunk(glb: bytes) -> bytes:
    clen = struct.unpack("<I", glb[12:16])[0]
    off = 20 + clen
    blen, ctype = struct.unpack("<I4s", glb[off:off + 8])
    if ctype != b"BIN\x00":
        raise ValueError("no binary chunk")
    return glb[off + 8:off + 8 + blen]


def _accessor(doc: dict, blob: bytes, index: int) -> np.ndarray:
    acc = doc["accessors"][index]
    if "sparse" in acc:
        raise ValueError("sparse accessors are not supported")
    view = doc["bufferViews"][acc["bufferView"]]
    dt = np.dtype(_DTYPE[acc["componentType"]])
    n, comps = acc["count"], _NCOMP[acc["type"]]
    base = view.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = view.get("byteStride") or dt.itemsize * comps
    if stride == dt.itemsize * comps:
        arr = np.frombuffer(blob, dtype=dt, count=n * comps, offset=base).reshape(n, comps)
    else:  # interleaved
        raw = np.frombuffer(blob, dtype=np.uint8, count=(n - 1) * stride + dt.itemsize * comps, offset=base)
        arr = np.lib.stride_tricks.as_strided(raw, shape=(n, dt.itemsize * comps), strides=(stride, 1)).copy()
        arr = arr.view(dt).reshape(n, comps)
    if acc.get("normalized"):
        arr = arr.astype(np.float32) / np.iinfo(dt).max
    return arr


def _image(doc: dict, blob: bytes, tex_info: dict | None) -> Image.Image | None:
    if not tex_info:
        return None
    src = doc["textures"][tex_info["index"]].get("source")
    if src is None:
        return None
    img = doc["images"][src]
    if "bufferView" not in img:
        raise ValueError("external textures are not supported")
    v = doc["bufferViews"][img["bufferView"]]
    data = blob[v.get("byteOffset", 0):v.get("byteOffset", 0) + v["byteLength"]]
    out = Image.open(io.BytesIO(data))
    out.load()
    return out


def read_glb_mesh(glb: bytes) -> MeshData:
    doc = read_glb_json(glb)
    for ext in doc.get("extensionsRequired", []):
        raise ValueError(f"required glTF extension {ext!r} is not supported")
    blob = _bin_chunk(glb)
    pos_parts, nor_parts, uv_parts, face_parts, offset = [], [], [], [], 0
    material = None
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            if prim.get("mode", 4) != 4:
                raise ValueError("only triangle lists are supported")
            attrs = prim["attributes"]
            pos = _accessor(doc, blob, attrs["POSITION"]).astype(np.float32)
            idx = _accessor(doc, blob, prim["indices"]).reshape(-1).astype(np.int64) if "indices" in prim else np.arange(len(pos))
            pos_parts.append(pos)
            face_parts.append(idx.reshape(-1, 3) + offset)
            nor_parts.append(_accessor(doc, blob, attrs["NORMAL"]).astype(np.float32) if "NORMAL" in attrs else None)
            uv_parts.append(_accessor(doc, blob, attrs["TEXCOORD_0"]).astype(np.float32) if "TEXCOORD_0" in attrs else None)
            offset += len(pos)
            material = material if material is not None else prim.get("material")
    if not pos_parts:
        raise ValueError("no mesh in file")
    normals = np.concatenate(nor_parts) if all(n is not None for n in nor_parts) else None
    uvs = np.concatenate(uv_parts) if all(u is not None for u in uv_parts) else None
    base = mr = None
    if material is not None:
        pbr = doc["materials"][material].get("pbrMetallicRoughness", {})
        base = _image(doc, blob, pbr.get("baseColorTexture"))
        mr = _image(doc, blob, pbr.get("metallicRoughnessTexture"))
    return MeshData(np.concatenate(pos_parts), np.concatenate(face_parts), normals, uvs, base, mr,
                    doc.get("asset", {}).get("extras", {}))
