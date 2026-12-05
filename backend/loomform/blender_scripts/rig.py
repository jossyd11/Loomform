# SPDX-License-Identifier: GPL-3.0-or-later
# This file runs inside Blender (GPL-3.0). It is kept GPL-compatible on purpose; see DECISIONS.md.
"""Give a mesh a simple bending chain and a looping sway animation. Runs in headless Blender:

  blender --background --factory-startup --python rig.py -- --in model.glb --out rigged.glb --bones 5

This is NOT a character rig. It puts N bones in a line from the base to the top of the object along
its tallest direction, weights each vertex to the two nearest bones by height, and keys a gentle
looping sway. It suits plants, poles, flags, banners and lamps. Review it before shipping."""
import argparse
import json
import math
import os
import sys

import bpy  # noqa: I001  (bpy must be imported before bmesh when run as a Python module)
import numpy as np
from mathutils import Vector


def parse():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    p = argparse.ArgumentParser()
    p.add_argument("--in", dest="inp", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--bones", type=int, default=5)
    p.add_argument("--frames", type=int, default=48)
    p.add_argument("--sway-degrees", type=float, default=6.0)
    p.add_argument("--max-faces", type=int, default=60000)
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


def main():
    a = parse()
    if not 2 <= a.bones <= 24:
        fail("bones must be between 2 and 24")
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

    co = np.array([v.co[:] for v in obj.data.vertices])
    lo, hi = co.min(axis=0), co.max(axis=0)
    height = float(hi[2] - lo[2])  # Blender's up is Z; the glTF exporter turns it into Y
    if height <= 1e-6:
        fail("the model has no height")
    cx, cy = float((lo[0] + hi[0]) / 2), float((lo[1] + hi[1]) / 2)

    arm_data = bpy.data.armatures.new("Armature")
    arm = bpy.data.objects.new("Armature", arm_data)
    bpy.context.scene.collection.objects.link(arm)
    select_only(arm)
    bpy.ops.object.mode_set(mode="EDIT")
    n = a.bones
    names = []
    prev = None
    for i in range(n):
        b = arm_data.edit_bones.new(f"bone_{i:02d}")
        b.head = Vector((cx, cy, lo[2] + height * i / n))
        b.tail = Vector((cx, cy, lo[2] + height * (i + 1) / n))
        if prev is not None:
            b.parent = prev
            b.use_connect = True
        prev = b
        names.append(b.name)
    bpy.ops.object.mode_set(mode="OBJECT")

    # linear weights by height: a vertex is shared between the two bones whose centres it lies between
    groups = [obj.vertex_groups.new(name=nm) for nm in names]
    for v in obj.data.vertices:
        u = min(max((v.co.z - lo[2]) / height * n - 0.5, 0.0), n - 1.0)  # position along the chain, in bone-centre units
        k = min(int(math.floor(u)), n - 1)
        f = u - k
        k2 = min(k + 1, n - 1)
        if k2 == k or f <= 1e-6:
            groups[k].add([v.index], 1.0, "REPLACE")
        else:
            groups[k].add([v.index], 1.0 - f, "REPLACE")
            groups[k2].add([v.index], f, "REPLACE")
    obj.parent = arm
    mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = arm

    # a looping sway: every bone leans a little, each one slightly behind the one below it
    select_only(arm)
    bpy.ops.object.mode_set(mode="POSE")
    scene = bpy.context.scene
    scene.render.fps = 24
    scene.frame_start, scene.frame_end = 1, a.frames
    amp = math.radians(a.sway_degrees)
    for f in range(1, a.frames + 1):
        t = (f - 1) / a.frames * 2 * math.pi  # frame `frames + 1` would equal frame 1: a seamless loop
        for i, nm in enumerate(names):
            pb = arm.pose.bones[nm]
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = (amp * 0.5 * math.sin(t - i * 0.5 + 1.0), amp * math.sin(t - i * 0.5), 0.0)
            pb.keyframe_insert("rotation_euler", frame=f)
    bpy.ops.object.mode_set(mode="OBJECT")
    if arm.animation_data and arm.animation_data.action:
        arm.animation_data.action.name = "sway"

    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.export_scene.gltf(filepath=a.out, export_format="GLB", use_selection=True, export_yup=True, export_animations=True,
                              export_skins=True, export_image_format="AUTO")
    print("LOOMFORM_RESULT " + json.dumps({"bones": n, "frames": a.frames, "height": height, "animation": "sway", "blender": bpy.app.version_string}))
    leave(0)


main()
