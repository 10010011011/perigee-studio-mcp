"""Animation, turntable, and VRM character helpers for StudioKit."""
from __future__ import annotations

import math
from typing import Any

import addon_utils
import bpy
from mathutils import Euler, Vector

from .shading import aim_at

VRM_POSES: dict[str, dict[str, tuple[float, float, float]]] = {
    "neutral": {},
    "call_idle": {"J_Bip_L_UpperArm": (0, 0, 55), "J_Bip_R_UpperArm": (0, 0, -55), "J_Bip_C_Head": (3, 0, -5)},
    "talking": {"J_Bip_L_UpperArm": (10, 0, 48), "J_Bip_R_UpperArm": (10, 0, -48), "J_Bip_C_Head": (-2, 4, 6)},
    "alert": {"J_Bip_C_Chest": (8, 0, 0), "J_Bip_C_Head": (-5, 0, 0), "J_Bip_L_UpperArm": (15, 0, 40), "J_Bip_R_UpperArm": (15, 0, -40)},
    "salute": {"J_Bip_R_UpperArm": (-45, 0, -25), "J_Bip_R_LowerArm": (-95, 0, 0), "J_Bip_C_Head": (0, 0, 4)},
}


def anim(obj: bpy.types.Object, keys: dict[int, dict[str, Any]]) -> None:
    for frame, props in sorted(keys.items()):
        f = int(frame)
        if "loc" in props:
            obj.location = props["loc"]
            obj.keyframe_insert(data_path="location", frame=f)
        if "rot" in props:
            obj.rotation_euler = Euler(tuple(math.radians(a) for a in props["rot"]), "XYZ")
            obj.keyframe_insert(data_path="rotation_euler", frame=f)
        if "scale" in props:
            obj.scale = props["scale"]
            obj.keyframe_insert(data_path="scale", frame=f)


def turntable(kit: Any, subject: bpy.types.Object, frames: int = 24, name: str = "turntable") -> None:
    anim(subject, {1: {"rot": (0, 0, 0)}, frames + 1: {"rot": (0, 0, 360)}})
    if subject.animation_data and subject.animation_data.action:
        for fc in subject.animation_data.action.fcurves:
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
    kit.clip(name, 1, frames, 12)


def ensure_vrm_addon() -> bool:
    """Explicitly enable io_scene_vrm at runtime because --factory-startup disables add-ons."""
    for name in ("bl_ext.blender_org.vrm", "bl_ext.user_default.vrm", "io_scene_vrm"):  # 4.2+ extension name first, legacy second
        if addon_utils.enable(name, default_set=False, persistent=False) is not None:
            return True
    return False


def load_vrm(kit: Any, rel_path: str, name: str = "character") -> bpy.types.Object:
    if not ensure_vrm_addon():
        raise RuntimeError("io_scene_vrm add-on could not be enabled")
    full = kit.workspace / rel_path
    if not full.exists():
        raise FileNotFoundError(f"VRM not found: {rel_path}")
    before = set(bpy.data.objects.keys())
    bpy.ops.import_scene.vrm(filepath=str(full))
    added = [bpy.data.objects[k] for k in bpy.data.objects.keys() if k not in before]
    arm = next((o for o in added if o.type == "ARMATURE"), added[0] if added else None)
    if arm is None:
        raise RuntimeError("VRM import produced no objects")
    arm.name = name
    return arm


def apply_pose(armature: bpy.types.Object, preset: str = "call_idle") -> None:
    if armature.type != "ARMATURE" or not armature.pose:
        return
    bones = VRM_POSES.get(preset, {})
    for bname, degs in bones.items():
        pb = armature.pose.bones.get(bname)
        if pb:
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = Euler(tuple(math.radians(a) for a in degs), "XYZ")


def set_expression(target: bpy.types.Object, name: str, weight: float = 1.0, frame: int | None = None) -> None:
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and (o == target or o.parent == target)]
    for m in meshes:
        sk = getattr(m.data, "shape_keys", None)
        if not sk:
            continue
        kb = sk.key_blocks.get(name) or next((k for k in sk.key_blocks if k.name.lower() == name.lower()), None)
        if kb:
            kb.value = max(0.0, min(1.0, weight))
            if frame is not None:
                kb.keyframe_insert(data_path="value", frame=int(frame))


def frame_subject(cam_obj: bpy.types.Object, subject: bpy.types.Object, margin: float = 1.35) -> None:
    bpy.context.view_layer.update()
    pts = [subject.matrix_world @ Vector(c) for c in subject.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    ctr = (mn + mx) * 0.5
    rad = max(0.2, (mx - mn).length * 0.5)
    fov = cam_obj.data.angle
    dist = (rad * margin) / max(0.1, math.tan(fov * 0.5))
    cam_obj.location = ctr + Vector((0, -dist, rad * 0.15))
    aim_at(cam_obj, ctr)
