"""Mesh and texture export without nvdiffrast.

Parts:
  bake_attributes / textures_from_attributes / build_glb   NumPy only, tested on CPU.
  extract_glb_cuda                                         needs CUDA, cumesh, flex_gemm. NOT tested
                                                           in the development sandbox (no GPU).

extract_glb_cuda follows the steps of `o_voxel.postprocess.to_glb` from the TRELLIS.2 project
(MIT licence, Copyright (c) Microsoft Corporation, commit 75fbf0183001ed9876c8dbb35de6b68552ee08bd),
keeping its call sequence for hole filling, remeshing, simplifying, UV unwrapping and trilinear
attribute sampling, and replacing its nvdiffrast rasterisation with `uvbake.rasterize_uv`.
The MIT notice is reproduced in THIRD_PARTY.md."""
from collections.abc import Callable

import numpy as np
from PIL import Image

from loomform.glb import build_pbr_glb

from .cutout import png_bytes
from .uvbake import dilate, interpolate, rasterize_uv


def bake_attributes(vertices: np.ndarray, faces: np.ndarray, uvs: np.ndarray, size: int,
                    sample: Callable[[np.ndarray], np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """For every covered texel of the UV atlas, find its 3D position and ask `sample` for the
    attributes there. Atlas row r holds v = (r + 0.5) / size, so row 0 is v = 0.
    Returns (attrs (size, size, C), mask (size, size))."""
    face_id, bary = rasterize_uv(uvs, faces, size)
    mask = face_id >= 0
    pos = interpolate(vertices, faces, face_id, bary)[mask]
    vals = np.asarray(sample(pos), dtype=np.float32)
    out = np.zeros((size, size, vals.shape[1]), dtype=np.float32)
    out[mask] = vals
    return out, mask


def textures_from_attributes(attrs: np.ndarray, mask: np.ndarray, layout: dict[str, slice],
                             dilate_iterations: int = 8) -> tuple[bytes, bytes]:
    """PBR attribute volume -> (base colour PNG, metallic-roughness PNG). Alpha is dropped:
    the GLB is opaque. glTF wants roughness in G and metallic in B."""
    def chan(name: str) -> np.ndarray:
        return np.clip(attrs[..., layout[name]] * 255.0, 0, 255).astype(np.uint8)

    base = dilate(chan("base_color"), mask, dilate_iterations)
    metallic = dilate(chan("metallic"), mask, dilate_iterations)
    rough = dilate(chan("roughness"), mask, dilate_iterations)
    mr = np.concatenate([np.zeros_like(metallic), rough, metallic], axis=-1)
    return png_bytes(Image.fromarray(base, "RGB")), png_bytes(Image.fromarray(mr, "RGB"))


def build_glb(vertices: np.ndarray, faces: np.ndarray, uvs: np.ndarray, normals: np.ndarray,
              base_png: bytes, mr_png: bytes, extras: dict | None = None) -> bytes:
    """Pack into a GLB. TRELLIS works Z-up; glTF is Y-up, so (x, y, z) -> (x, z, -y).
    V is not flipped: atlas row 0 is written as the top image row and glTF samples the top row at v = 0,
    and `bake_attributes` put v = 0 in row 0."""
    def zup_to_yup(a: np.ndarray) -> np.ndarray:
        return np.stack([a[:, 0], a[:, 2], -a[:, 1]], axis=1)

    return build_pbr_glb(
        zup_to_yup(vertices).astype("<f4").tobytes(), zup_to_yup(normals).astype("<f4").tobytes(),
        np.asarray(uvs, dtype="<f4").tobytes(), np.asarray(faces, dtype="<u4").tobytes(),
        base_png, mr_png, extras=extras, double_sided=False, generator="Loomform GPU worker")


def extract_glb_cuda(mesh, target_faces: int, texture_size: int, extras: dict | None = None,
                     verbose: bool = False) -> tuple[bytes, dict]:  # pragma: no cover (needs a GPU)
    """TRELLIS.2 `MeshWithVoxel` -> (GLB bytes, stats). NOT run in the dev sandbox."""
    import cumesh
    import torch
    from flex_gemm.ops.grid_sample import grid_sample_3d

    aabb = torch.tensor([[-0.5, -0.5, -0.5], [0.5, 0.5, 0.5]], dtype=torch.float32, device="cuda")
    coords, attr_volume, layout = mesh.coords.cuda(), mesh.attrs.cuda(), mesh.layout
    voxel_size = torch.tensor(np.broadcast_to(np.asarray(mesh.voxel_size, dtype=np.float32), (3,)).copy(), device="cuda")
    grid_size = ((aabb[1] - aabb[0]) / voxel_size).round().int()

    vertices, faces = mesh.vertices.cuda(), mesh.faces.cuda()
    cm = cumesh.CuMesh()
    cm.init(vertices, faces)
    cm.fill_holes(max_hole_perimeter=3e-2)
    vertices, faces = cm.read()
    bvh = cumesh.cuBVH(vertices, faces)

    center = aabb.mean(dim=0)
    scale = (aabb[1] - aabb[0]).max().item()
    resolution = grid_size.max().item()
    band = 1
    cm.init(*cumesh.remeshing.remesh_narrow_band_dc(
        vertices, faces, center=center, scale=(resolution + 3 * band) / resolution * scale,
        resolution=resolution, band=band, project_back=0, verbose=verbose, bvh=bvh))
    cm.simplify(target_faces, verbose=verbose)

    out_vertices, out_faces, out_uvs, out_vmaps = cm.uv_unwrap(
        compute_charts_kwargs={"threshold_cone_half_angle_rad": np.radians(90.0), "refine_iterations": 0,
                               "global_iterations": 1, "smooth_strength": 1},
        return_vmaps=True, verbose=verbose)
    cm.compute_vertex_normals()
    out_normals = cm.read_vertex_normals()[out_vmaps.cuda()]

    v_np, f_np = out_vertices.cpu().numpy(), out_faces.cpu().numpy().astype(np.int64)
    uv_np, n_np = out_uvs.cpu().numpy(), out_normals.cpu().numpy()

    def sample(pos_np: np.ndarray) -> np.ndarray:
        # Snap each texel's 3D position onto the original (high-detail) surface, then read the voxel attributes there.
        pos = torch.from_numpy(pos_np).float().cuda()
        _, face_id, uvw = bvh.unsigned_distance(pos, return_uvw=True)
        tri = vertices[faces[face_id.long()]]
        on_surface = (tri * uvw.unsqueeze(-1)).sum(dim=1)
        vals = grid_sample_3d(
            attr_volume, torch.cat([torch.zeros_like(coords[:, :1]), coords], dim=-1),
            shape=torch.Size([1, attr_volume.shape[1], *grid_size.tolist()]),
            grid=((on_surface - aabb[0]) / voxel_size).reshape(1, -1, 3), mode="trilinear")
        return vals.cpu().numpy()

    attrs, mask = bake_attributes(v_np, f_np, uv_np, texture_size, sample)
    base_png, mr_png = textures_from_attributes(attrs, mask, layout)
    glb = build_glb(v_np, f_np, uv_np, n_np, base_png, mr_png, extras)
    return glb, {"vertices": int(len(v_np)), "faces": int(len(f_np)), "texture_size": texture_size}
