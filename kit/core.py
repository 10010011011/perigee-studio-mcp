"""Core StudioKit class: named parts, groups, semantic anchors, attach, snap_to_ground, align, and manifest."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import bpy
from mathutils import Euler, Vector

from . import anim_vrm, geometry, shading

FACE_NORMALS: dict[str, tuple[float, float, float]] = {
    "top": (0, 0, 1), "+z": (0, 0, 1),
    "bottom": (0, 0, -1), "-z": (0, 0, -1),
    "front": (0, -1, 0), "-y": (0, -1, 0),
    "back": (0, 1, 0), "+y": (0, 1, 0),
    "right": (1, 0, 0), "+x": (1, 0, 0),
    "left": (-1, 0, 0), "-x": (-1, 0, 0),
}


def world_bbox(obj: bpy.types.Object) -> tuple[Vector, Vector]:
    bpy.context.view_layer.update()
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return mn, mx


class StudioKit:
    """High-level Blender Python authoring API for AI agents (1 unit = 1m, Z-up)."""

    def __init__(self, workspace: str, cache_dir: str) -> None:
        self.workspace = Path(workspace)
        self.cache_dir = Path(cache_dir)
        self.anchors: dict[str, dict[str, tuple[float, float, float]]] = {}
        self.attached_pairs: list[tuple[str, str]] = []
        self.cameras: dict[str, dict[str, Any]] = {}
        self.safe_zones: dict[str, dict[str, Any]] = {}
        self.clips: dict[str, dict[str, Any]] = {}
        self.look_name: str = "clean_studio"
        self._materials: dict[str, bpy.types.Material] = {}

    def _resolve_obj(self, ref: str | bpy.types.Object) -> bpy.types.Object:
        if isinstance(ref, bpy.types.Object):
            return ref
        obj = bpy.data.objects.get(ref)
        if obj is None:
            raise ValueError(f"object not found: {ref}")
        return obj

    def part(
        self,
        name: str,
        prim: str = "cube",
        size: tuple[float, float, float] | float = (1.0, 1.0, 1.0),
        loc: tuple[float, float, float] = (0.0, 0.0, 0.0),
        rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
        mat: str | bpy.types.Material | None = None,
        parent: str | bpy.types.Object | None = None,
        segments: int = 24,
    ) -> bpy.types.Object:
        """Create a named mesh primitive (cube, cylinder, sphere, cone, plane, torus) in metres."""
        sx, sy, sz = (size, size, size) if isinstance(size, (int, float)) else size
        if prim == "cube":
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
            obj = bpy.context.active_object
            obj.scale = (sx, sy, sz)
        elif prim == "cylinder":
            bpy.ops.mesh.primitive_cylinder_add(vertices=segments, radius=0.5, depth=1.0, location=loc)
            obj = bpy.context.active_object
            obj.scale = (sx, sy, sz)
        elif prim == "sphere":
            bpy.ops.mesh.primitive_uv_sphere_add(segments=segments, ring_count=max(8, segments // 2), radius=0.5, location=loc)
            obj = bpy.context.active_object
            obj.scale = (sx, sy, sz)
        elif prim == "cone":
            bpy.ops.mesh.primitive_cone_add(vertices=segments, radius1=0.5, depth=1.0, location=loc)
            obj = bpy.context.active_object
            obj.scale = (sx, sy, sz)
        elif prim == "plane":
            bpy.ops.mesh.primitive_plane_add(size=1.0, location=loc)
            obj = bpy.context.active_object
            obj.scale = (sx, sy, 1.0)
        elif prim == "torus":
            bpy.ops.mesh.primitive_torus_add(major_radius=sx * 0.5, minor_radius=sy * 0.15, location=loc)
            obj = bpy.context.active_object
        else:
            raise ValueError(f"unknown prim: {prim}")

        obj.name = name
        obj.rotation_euler = Euler(tuple(math.radians(a) for a in rot), "XYZ")
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        if mat is not None:
            m = self.mat(mat) if isinstance(mat, str) else mat
            obj.data.materials.clear()
            obj.data.materials.append(m)
        if parent is not None:
            obj.parent = self._resolve_obj(parent)
        return obj

    def group(self, name: str, parts: list[str | bpy.types.Object]) -> bpy.types.Collection:
        """Group named parts into a Blender Collection."""
        col = bpy.data.collections.get(name) or bpy.data.collections.new(name)
        if col.name not in bpy.context.scene.collection.children:
            bpy.context.scene.collection.children.link(col)
        for p in parts:
            obj = self._resolve_obj(p)
            if obj.name not in col.objects:
                col.objects.link(obj)
        return col

    def anchor(self, part: str | bpy.types.Object, face_or_name: str, offset: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> str:
        """Declare a named anchor on a part (built-in faces: top, bottom, front, back, left, right, or custom)."""
        obj = self._resolve_obj(part)
        mn, mx = world_bbox(obj)
        ctr = (mn + mx) * 0.5
        ext = (mx - mn) * 0.5
        n = FACE_NORMALS.get(face_or_name.lower(), (0, 0, 0))
        pt = Vector((ctr.x + n[0] * ext.x + offset[0], ctr.y + n[1] * ext.y + offset[1], ctr.z + n[2] * ext.z + offset[2]))
        self.anchors.setdefault(obj.name, {})[face_or_name] = (pt.x, pt.y, pt.z)
        return f"{obj.name}.{face_or_name}"

    def _eval_anchor(self, ref: str) -> Vector:
        if "." not in ref:
            raise ValueError(f"anchor ref must be 'part.face': {ref}")
        pname, aname = ref.split(".", 1)
        if pname in self.anchors and aname in self.anchors[pname]:
            return Vector(self.anchors[pname][aname])
        obj = self._resolve_obj(pname)
        self.anchor(obj, aname)
        return Vector(self.anchors[obj.name][aname])

    def attach(
        self,
        child: str | bpy.types.Object,
        to: str,
        at: str = "bottom",
        offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
        parent: bool = False,
    ) -> bpy.types.Object:
        """Attach child's anchor (`at`) onto target anchor (`to`, e.g. 'crate.top') with optional offset."""
        cobj = self._resolve_obj(child)
        target_pt = self._eval_anchor(to)
        src_pt = self._eval_anchor(f"{cobj.name}.{at}")
        delta = target_pt - src_pt + Vector(offset)
        cobj.location = Vector(cobj.location) + delta
        bpy.context.view_layer.update()
        parent_name = to.split(".", 1)[0]
        self.attached_pairs.append((cobj.name, parent_name))
        if parent:
            pobj = self._resolve_obj(parent_name)
            cobj.parent = pobj
            # keep world position: without this the child shifts by the parent's own offset
            cobj.matrix_parent_inverse = pobj.matrix_world.inverted()
        return cobj

    def snap_to_ground(self, part: str | bpy.types.Object, z: float = 0.0) -> bpy.types.Object:
        """Rest part bottom exactly on z (default 0.0m)."""
        obj = self._resolve_obj(part)
        mn, _ = world_bbox(obj)
        obj.location.z += z - mn.z
        bpy.context.view_layer.update()
        return obj

    def align(self, parts: list[str | bpy.types.Object], axis: str = "x", value: float = 0.0) -> None:
        """Align centers of parts along x, y, or z."""
        idx = {"x": 0, "y": 1, "z": 2}[axis.lower()]
        for p in parts:
            obj = self._resolve_obj(p)
            mn, mx = world_bbox(obj)
            ctr = (mn + mx) * 0.5
            loc = Vector(obj.location)
            loc[idx] += value - ctr[idx]
            obj.location = loc
        bpy.context.view_layer.update()

    # Delegated hard-surface helpers
    def bevel(self, part: Any, width: float = 0.02, segments: int = 3) -> bpy.types.Object:
        """Add bevel modifier to part."""
        return geometry.bevel(self._resolve_obj(part), width, segments)

    def boolean(self, a: Any, b: Any, op: str = "DIFFERENCE", solver: str = "FAST", hide_b: bool = True) -> bpy.types.Object:
        """Boolean CSG (UNION, DIFFERENCE, INTERSECT) between parts a and b."""
        return geometry.boolean(self._resolve_obj(a), self._resolve_obj(b), op, solver, hide_b)

    def mirror(self, part: Any, axis: str = "x") -> bpy.types.Object:
        """Mirror part across x, y, or z."""
        return geometry.mirror(self._resolve_obj(part), axis)

    def array(self, part: Any, count: int = 3, step: tuple[float, float, float] = (1.0, 0.0, 0.0)) -> bpy.types.Object:
        """Linear array modifier with constant metre offset."""
        return geometry.array(self._resolve_obj(part), count, step)

    def radial_array(self, part: Any, count: int = 6, axis: str = "z") -> list[bpy.types.Object]:
        """Duplicate part radially around world origin."""
        return geometry.radial_array(self._resolve_obj(part), count, axis)

    def pipe(self, name: str, points: list[tuple[float, float, float]], radius: float = 0.03, mat: str | None = None) -> bpy.types.Object:
        """Create a spline-swept cable or pipe along 3D points."""
        obj = geometry.pipe(name, points, radius)
        if mat:
            obj.data.materials.append(self.mat(mat))
        return obj

    def panel(self, part: Any, inset: float = 0.03, depth: float = -0.015) -> bpy.types.Object:
        """Inset top faces of part to create recessed sci-fi panel lines."""
        return geometry.panel(self._resolve_obj(part), inset, depth)

    # Delegated shading / lighting / camera helpers
    def mat(self, name: str, color: tuple[float, float, float] | None = None, metallic: float | None = None, roughness: float | None = None, emission: float = 0.0) -> bpy.types.Material:
        """Get or create a curated PBR material preset."""
        return shading.mat(self, name, color, metallic, roughness, emission)

    def ph_mat(self, asset_id: str, res: str = "1k") -> bpy.types.Material:
        """Build a Blender PBR material from a cached Poly Haven texture set."""
        return shading.ph_mat(self, asset_id, res)

    def rig(self, name: str = "studio_3pt") -> None:
        """Load a named lighting rig (studio_3pt, cold_scifi_interior, black_hole_rim, videocall_backdrop)."""
        shading.rig(name)

    def hdri(self, asset_id: str, rotation: float = 0.0, strength: float = 1.0) -> None:
        """Load a cached Poly Haven HDRI into the scene world."""
        shading.hdri(self, asset_id, rotation, strength)

    def cam(self, name: str, loc: tuple[float, float, float], look_at: tuple[float, float, float] = (0, 0, 0), lens: float = 35.0, aspect: tuple[int, int] = (16, 9)) -> bpy.types.Object:
        """Create and register a named camera aimed at look_at."""
        return shading.cam(self, name, loc, look_at, lens, aspect)

    def look(self, name: str = "clean_studio") -> None:
        """Select named compositor look preset."""
        self.look_name = name

    def safe_zone(self, cam: str, character: tuple[float, float, float, float] = (0.55, 0.15, 0.95, 0.95), hud: tuple[float, float, float, float] = (0.05, 0.05, 0.95, 0.95)) -> None:
        """Declare normalized [x0,y0,x1,y1] composition safe zones for a camera."""
        self.safe_zones[cam] = {"character": list(character), "hud": list(hud)}

    # Delegated animation & VRM helpers
    def anim(self, obj: Any, keys: dict[int, dict[str, Any]]) -> None:
        """Keyframe loc, rot (deg), or scale on an object: {frame: {'loc':..., 'rot':..., 'scale':...}}."""
        anim_vrm.anim(self._resolve_obj(obj), keys)

    def clip(self, name: str, start: int, end: int, fps: int = 12) -> None:
        """Register a named animation clip."""
        self.clips[name] = {"start": start, "end": end, "fps": fps}

    def turntable(self, subject: Any, frames: int = 24, name: str = "turntable") -> None:
        """Create a seamless 360-degree Z turntable clip on subject."""
        anim_vrm.turntable(self, self._resolve_obj(subject), frames, name)

    def cam_move(self, cam: str, keys: dict[int, dict[str, Any]]) -> None:
        """Animate a named camera along keyframes."""
        anim_vrm.anim(self._resolve_obj(cam), keys)

    def vrm(self, rel_path: str, name: str = "character") -> bpy.types.Object:
        """Import a .vrm avatar from workspace using runtime-enabled io_scene_vrm."""
        return anim_vrm.load_vrm(self, rel_path, name)

    def pose(self, target: Any, preset: str = "call_idle") -> None:
        """Apply a named VRM pose preset (neutral, call_idle, talking, alert, salute)."""
        anim_vrm.apply_pose(self._resolve_obj(target), preset)

    def expression(self, target: Any, name: str, weight: float = 1.0, frame: int | None = None) -> None:
        """Set a VRM facial expression shape key weight (optionally keyframed)."""
        anim_vrm.set_expression(self._resolve_obj(target), name, weight, frame)

    def look_at(self, obj: Any, target: tuple[float, float, float]) -> None:
        """Aim an object or camera toward a 3D world point."""
        shading.aim_at(self._resolve_obj(obj), Vector(target))

    def frame(self, cam_name: str, subject: Any, margin: float = 1.35) -> None:
        """Auto-frame a named camera to fit a subject cleanly."""
        anim_vrm.frame_subject(self._resolve_obj(cam_name), self._resolve_obj(subject), margin)

    def manifest(self) -> dict[str, Any]:
        parts = []
        for obj in bpy.data.objects:
            if obj.type == "MESH":
                mn, mx = world_bbox(obj)
                parts.append({"name": obj.name, "min": [round(v, 3) for v in mn], "max": [round(v, 3) for v in mx]})
        return {
            "parts": parts,
            "anchors": self.anchors,
            "attached_pairs": self.attached_pairs,
            "cameras": self.cameras,
            "safe_zones": self.safe_zones,
            "clips": self.clips,
            "look": self.look_name,
        }
