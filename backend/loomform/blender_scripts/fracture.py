# SPDX-License-Identifier: GPL-3.0-or-later
# This file runs inside Blender (GPL-3.0). It is kept GPL-compatible on purpose; see DECISIONS.md.
"""Split a mesh into physics-ready pieces (a Voronoi fracture). Runs in headless Blender:

  blender --background --factory-startup --python fracture.py -- --in model.glb --out DIR --pieces 8 --seed 1

Writes DIR/pieces.glb (one object per piece, origin at the piece's centre of mass, cut faces in a
second material), DIR/parts.npz (vertices and triangles per piece) and prints LOOMFORM_RESULT {json}
with, for every piece, its volume, centre of mass, bounding box and whether it is a closed solid,
and for every pair of neighbouring pieces the area and place of the surface where they were cut apart."""
import argparse
import json
import os
import random
import sys

import bpy
import bmesh
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def parse():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="inp", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--pieces", type=int, default=8)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--max-faces", type=int, default=20000)
    return p.parse_args(argv)


def leave(code):
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


def fail(msg):
    print("LOOMFORM_ERROR " + json.dumps({"error": msg}))
    leave(3)


def select_only(obj):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def inside_points(bvh, lo, hi, n, rng):
    """Random points inside the solid: a ray along +X from the point must cross the surface an odd number of times."""
    pts, tries = [], 0
    eps = 1e-5 * float((Vector(hi) - Vector(lo)).length or 1.0)  # a nudge past each surface hit, relative to the model's size
    while len(pts) < n and tries < n * 60:
        tries += 1
        p = Vector([rng.uniform(lo[i], hi[i]) for i in range(3)])
        crossings, origin = 0, p.copy()
        while crossings < 200:
            hit, _, _, _ = bvh.ray_cast(origin, Vector((1, 0, 0)))
            if hit is None:
                break
            crossings += 1
            origin = hit + Vector((eps, 0, 0))
        if crossings % 2 == 1:
            pts.append(p)
    return pts


def farthest_points(cands, k):
    chosen = [cands[0]]
    d = [(c - chosen[0]).length for c in cands]
    while len(chosen) < min(k, len(cands)):
        i = max(range(len(cands)), key=lambda j: d[j])
        chosen.append(cands[i])
        d = [min(d[j], (cands[j] - cands[i]).length) for j in range(len(cands))]
    return chosen


def mesh_arrays(bm):
    bm.verts.ensure_lookup_table()
    verts = np.array([v.co[:] for v in bm.verts], dtype=np.float64)
    tris = np.array([[v.index for v in f.verts] for f in bm.faces if len(f.verts) == 3], dtype=np.int64)
    return verts, tris


def volume_and_com(verts, tris):
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    v6 = np.einsum("ij,ij->i", a, np.cross(b, c))  # six times the signed volume of each tetrahedron to the origin
    vol = v6.sum() / 6.0
    if abs(vol) < 1e-12:
        return 0.0, verts.mean(axis=0)
    com = ((a + b + c) * v6[:, None] / 24.0).sum(axis=0) / (v6.sum() / 6.0)
    return abs(vol), com


def main():
    a = parse()
    os.makedirs(a.out, exist_ok=True)
    rng = random.Random(a.seed)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=a.inp, merge_vertices=True)
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not meshes:
        fail("the file has no mesh")
    select_only(meshes[0])
    for o in meshes:
        o.select_set(True)
    if len(meshes) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    if len(obj.data.polygons) > a.max_faces:
        mod = obj.modifiers.new("d", "DECIMATE")
        mod.ratio = a.max_faces / len(obj.data.polygons)
        bpy.ops.object.modifier_apply(modifier=mod.name)

    base = bmesh.new()
    base.from_mesh(obj.data)
    pts = np.array([v.co[:] for v in base.verts])
    weld = 1e-6 * float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)) or 1.0)  # relative, so the units do not matter
    bmesh.ops.remove_doubles(base, verts=base.verts, dist=weld)
    bmesh.ops.recalc_face_normals(base, faces=base.faces)
    bmesh.ops.triangulate(base, faces=base.faces)
    if not base.faces:
        fail("nothing is left after cleaning")
    watertight = all(e.is_manifold for e in base.edges)
    bvh = BVHTree.FromBMesh(base)
    verts0 = np.array([v.co[:] for v in base.verts])
    lo, hi = verts0.min(axis=0), verts0.max(axis=0)
    diag = float(np.linalg.norm(hi - lo)) or 1.0
    tol = 1e-5 * diag  # tolerances scale with the model, whatever units it was made in

    cands = inside_points(bvh, lo, hi, 600, rng)
    if len(cands) < max(a.pieces, 2):
        fail("the model does not look like a closed solid, so it cannot be fractured")
    seeds = farthest_points(cands, a.pieces)

    pieces = []
    for i, s in enumerate(seeds):
        bm = base.copy()
        for j, t in enumerate(seeds):
            if i == j:
                continue
            geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
            bmesh.ops.bisect_plane(bm, geom=geom, dist=tol * 0.1, plane_co=(s + t) / 2, plane_no=(t - s).normalized(), clear_outer=True)
            boundary = [e for e in bm.edges if e.is_boundary]
            if boundary:
                bmesh.ops.holes_fill(bm, edges=boundary, sides=0)
        if len(bm.faces) < 8:
            bm.free()
            continue
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bmesh.ops.triangulate(bm, faces=bm.faces)
        pieces.append((i, s, bm))
    if len(pieces) < 2:
        fail("the model could not be split into at least two pieces")

    out_parts, npz, joints = [], {}, []
    mat_outer = bpy.data.materials.new("surface")
    mat_inner = bpy.data.materials.new("interior")
    mat_inner.diffuse_color = (0.25, 0.2, 0.15, 1)
    names = []
    for k, (i, s, bm) in enumerate(pieces):
        verts, tris = mesh_arrays(bm)
        closed = all(e.is_manifold for e in bm.edges)
        vol, com = volume_and_com(verts, tris)
        if not closed or vol <= 0:
            vol = float(np.prod(verts.max(0) - verts.min(0))) * 0.5
        # faces lying on a cut plane get the interior material; remember their area per neighbour
        tri_p = verts[tris]
        normal = np.cross(tri_p[:, 1] - tri_p[:, 0], tri_p[:, 2] - tri_p[:, 0])
        area = np.linalg.norm(normal, axis=1) / 2
        normal = normal / np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
        centre = tri_p.mean(axis=1)
        cut_face = np.zeros(len(tris), dtype=bool)
        for j, (jj, t, _) in enumerate(pieces):
            if jj == i:
                continue
            n = np.array((t - s).normalized()[:])
            mid = np.array(((s + t) / 2)[:])
            on_plane = (np.abs((tri_p - mid) @ n).max(axis=1) < 10 * tol) & (np.abs(normal @ n) > 0.98)
            cut_face |= on_plane
            if on_plane.any() and k < j:
                joints.append({"a": k, "b": j, "area": float(area[on_plane].sum()),
                               "anchor": ((centre[on_plane] * area[on_plane][:, None]).sum(0) / area[on_plane].sum()).tolist(),
                               "normal": n.tolist()})
        for f, c in zip([f for f in bm.faces if len(f.verts) == 3], cut_face):
            f.material_index = 1 if c else 0
        me = bpy.data.meshes.new(f"part_{k:02d}")
        bm.verts.ensure_lookup_table()
        for v in bm.verts:
            v.co -= Vector(com)
        bm.to_mesh(me)
        me.materials.append(mat_outer)
        me.materials.append(mat_inner)
        o = bpy.data.objects.new(f"part_{k:02d}", me)
        o.location = Vector(com)
        bpy.context.scene.collection.objects.link(o)
        names.append(o.name)
        bm.free()
        out_parts.append({"id": f"part_{k:02d}", "volume": float(vol), "com": com.tolist(), "bbox": {"min": verts.min(0).tolist(), "max": verts.max(0).tolist()},
                          "faces": int(len(tris)), "closed": bool(closed), "cut_area": float(area[cut_face].sum())})
        npz[f"v{k}"] = verts.astype(np.float32)
        npz[f"f{k}"] = tris.astype(np.int32)
    np.savez_compressed(os.path.join(a.out, "parts.npz"), **npz)

    bpy.ops.object.select_all(action="DESELECT")
    for n in names:
        bpy.data.objects[n].select_set(True)
    bpy.ops.export_scene.gltf(filepath=os.path.join(a.out, "pieces.glb"), export_format="GLB", use_selection=True, export_yup=True,
                              export_image_format="AUTO")
    # positions in the report are in Blender's Z-up space; convert to glTF's Y-up: (x, y, z) -> (x, z, -y)
    def up(p):
        return [p[0], p[2], -p[1]]

    for p in out_parts:
        p["com"] = up(p["com"])
        lo_, hi_ = up(p["bbox"]["min"]), up(p["bbox"]["max"])
        p["bbox"] = {"min": [min(lo_[i], hi_[i]) for i in range(3)], "max": [max(lo_[i], hi_[i]) for i in range(3)]}
    for j in joints:
        j["anchor"], j["normal"] = up(j["anchor"]), up(j["normal"])
    print("LOOMFORM_RESULT " + json.dumps({"parts": out_parts, "joints": joints, "watertight": watertight, "blender": bpy.app.version_string}))
    leave(0)


main()
