# SPDX-License-Identifier: GPL-3.0-or-later
# This file runs inside Blender (GPL-3.0). It is kept GPL-compatible on purpose; see DECISIONS.md.
"""Clean a generated mesh and make three levels of detail. Runs in headless Blender:

  blender --background --factory-startup --python finish_geometry.py -- --in model.glb --out DIR --lod0 40000 --lod1 10000 --lod2 2500

Writes DIR/lod0.glb, lod1.glb, lod2.glb (geometry and UVs; Loomform replaces the textures
afterwards) and prints one line: LOOMFORM_RESULT {json}."""
import argparse
import json
import os
import sys

import bpy
import bmesh


def parse():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="inp", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--lod0", type=int, default=40000)
    p.add_argument("--lod1", type=int, default=10000)
    p.add_argument("--lod2", type=int, default=2500)
    return p.parse_args(argv)


def leave(code):
    """Exit at once. When Blender is used as a Python module, normal interpreter shutdown can
    hang for a long time and crash; the result is already on stdout, so skip it."""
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


def face_count(obj):
    return len(obj.data.polygons)


def decimate_copy(src, target, name):
    copy = src.copy()
    copy.data = src.data.copy()
    copy.name = name
    bpy.context.scene.collection.objects.link(copy)
    n = face_count(copy)
    if n > target:
        select_only(copy)
        mod = copy.modifiers.new("loomform_decimate", "DECIMATE")
        mod.decimate_type = "COLLAPSE"
        mod.ratio = max(target / n, 0.001)
        mod.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=mod.name)
    return copy


def export(obj, path):
    select_only(obj)
    bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True, export_yup=True,
                              export_image_format="AUTO", export_apply=False)


def main():
    a = parse()
    os.makedirs(a.out, exist_ok=True)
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
    if not obj.data.uv_layers:
        fail("the mesh has no UV map")

    bm = bmesh.new()
    bm.from_mesh(obj.data)
    before = len(bm.faces)
    co = [v.co for v in bm.verts]
    size = max((max(c[i] for c in co) - min(c[i] for c in co)) for i in range(3)) if co else 1.0
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-6 * (size or 1.0))  # relative, so the units do not matter
    bmesh.ops.dissolve_degenerate(bm, dist=1e-7 * (size or 1.0), edges=bm.edges)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    open_edges = sum(1 for e in bm.edges if not e.is_manifold)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    cleaned = face_count(obj)
    if cleaned == 0:
        fail("nothing is left after cleaning")

    lods = {}
    for name, target in (("lod0", a.lod0), ("lod1", a.lod1), ("lod2", a.lod2)):
        o = decimate_copy(obj, target, name)
        export(o, os.path.join(a.out, name + ".glb"))
        lods[name] = {"faces": face_count(o), "target": target}
    print("LOOMFORM_RESULT " + json.dumps({"faces_in": before, "faces_clean": cleaned, "open_edges": open_edges,
                                           "lods": lods, "blender": bpy.app.version_string}))
    leave(0)


main()
