"""Hard-surface geometry helpers for StudioKit: bevel, boolean CSG, mirror, arrays, pipes, and panels."""
from __future__ import annotations

import math
import bmesh
import bpy
from mathutils import Vector


def bevel(obj: bpy.types.Object, width: float = 0.02, segments: int = 3) -> bpy.types.Object:
    mod = obj.modifiers.new(name="Bevel", type="BEVEL")
    mod.width = width
    mod.segments = segments
    mod.limit_method = "ANGLE"
    return obj


def boolean(
    a: bpy.types.Object,
    b: bpy.types.Object,
    op: str = "DIFFERENCE",
    solver: str = "FAST",
    hide_b: bool = True,
) -> bpy.types.Object:
    mod = a.modifiers.new(name=f"Bool_{b.name}", type="BOOLEAN")
    mod.operation = op.upper()
    mod.object = b
    mod.solver = solver.upper()
    if hide_b:
        b.hide_viewport = True
        b.hide_render = True
        b.display_type = "WIRE"
    return a


def mirror(obj: bpy.types.Object, axis: str = "x") -> bpy.types.Object:
    mod = obj.modifiers.new(name="Mirror", type="MIRROR")
    ax = axis.lower()
    mod.use_axis = (ax == "x", ax == "y", ax == "z")
    return obj


def array(obj: bpy.types.Object, count: int = 3, step: tuple[float, float, float] = (1.0, 0.0, 0.0)) -> bpy.types.Object:
    mod = obj.modifiers.new(name="Array", type="ARRAY")
    mod.count = max(1, count)
    mod.use_relative_offset = False
    mod.use_constant_offset = True
    mod.constant_offset_displace = step
    return obj


def radial_array(obj: bpy.types.Object, count: int = 6, axis: str = "z") -> list[bpy.types.Object]:
    created = [obj]
    idx = {"x": 0, "y": 1, "z": 2}[axis.lower()]
    for i in range(1, max(1, count)):
        dup = obj.copy()
        dup.data = obj.data.copy()
        dup.name = f"{obj.name}_{i}"
        ang = 2.0 * math.pi * i / count
        pos = Vector(obj.location)
        if idx == 2:
            c, s = math.cos(ang), math.sin(ang)
            dup.location = (pos.x * c - pos.y * s, pos.x * s + pos.y * c, pos.z)
            dup.rotation_euler.z += ang
        elif idx == 0:
            c, s = math.cos(ang), math.sin(ang)
            dup.location = (pos.x, pos.y * c - pos.z * s, pos.y * s + pos.z * c)
            dup.rotation_euler.x += ang
        else:
            c, s = math.cos(ang), math.sin(ang)
            dup.location = (pos.x * c + pos.z * s, pos.y, -pos.x * s + pos.z * c)
            dup.rotation_euler.y += ang
        bpy.context.scene.collection.objects.link(dup)
        created.append(dup)
    return created


def pipe(name: str, points: list[tuple[float, float, float]], radius: float = 0.03) -> bpy.types.Object:
    curve = bpy.data.curves.new(name=f"{name}_curve", type="CURVE")
    curve.dimensions = "3D"
    curve.bevel_depth = radius
    curve.bevel_resolution = 4
    spline = curve.splines.new("POLY")
    spline.points.add(max(0, len(points) - 1))
    for i, pt in enumerate(points):
        spline.points[i].co = (pt[0], pt[1], pt[2], 1.0)
    obj = bpy.data.objects.new(name, curve)
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.convert(target="MESH")
    obj.select_set(False)
    return obj


def panel(obj: bpy.types.Object, inset: float = 0.03, depth: float = -0.015) -> bpy.types.Object:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    top_faces = [f for f in bm.faces if f.normal.z > 0.7]
    if top_faces:
        bmesh.ops.inset_individual(bm, faces=top_faces, thickness=inset, depth=depth)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return obj
