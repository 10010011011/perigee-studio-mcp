"""Materials, Poly Haven PBR loader, lighting rigs, HDRIs, and cameras for StudioKit."""
from __future__ import annotations

import math
from typing import Any

import bpy
from mathutils import Vector

PRESET_MATS: dict[str, dict[str, Any]] = {
    "hull_metal": {"color": (0.28, 0.31, 0.35), "metallic": 0.85, "roughness": 0.38},
    "painted_panel": {"color": (0.76, 0.74, 0.69), "metallic": 0.15, "roughness": 0.48},
    "warning_orange": {"color": (0.85, 0.32, 0.07), "metallic": 0.1, "roughness": 0.42},
    "dark_rubber": {"color": (0.06, 0.06, 0.07), "metallic": 0.0, "roughness": 0.78},
    "glass": {"color": (0.75, 0.88, 0.96), "metallic": 0.0, "roughness": 0.06, "transmission": 0.9},
    "emissive_cyan": {"color": (0.15, 0.75, 0.95), "metallic": 0.0, "roughness": 0.2, "emission": 4.0},
    "emissive_amber": {"color": (0.98, 0.55, 0.12), "metallic": 0.0, "roughness": 0.2, "emission": 4.0},
}


def mat(
    kit: Any,
    name: str,
    color: tuple[float, float, float] | None = None,
    metallic: float | None = None,
    roughness: float | None = None,
    emission: float = 0.0,
) -> bpy.types.Material:
    if name in kit._materials and color is None and metallic is None and roughness is None and emission == 0.0:
        return kit._materials[name]
    preset = PRESET_MATS.get(name, {"color": (0.5, 0.5, 0.5), "metallic": 0.0, "roughness": 0.5})
    m = bpy.data.materials.new(name=name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    c = color or preset["color"]
    bsdf.inputs["Base Color"].default_value = (c[0], c[1], c[2], 1.0)
    bsdf.inputs["Metallic"].default_value = preset["metallic"] if metallic is None else metallic
    bsdf.inputs["Roughness"].default_value = preset["roughness"] if roughness is None else roughness
    if preset.get("transmission") and "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = preset["transmission"]
    em = emission if emission > 0 else preset.get("emission", 0.0)
    if em > 0:
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (c[0], c[1], c[2], 1.0)
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = em
    kit._materials[name] = m
    return m


def ph_mat(kit: Any, asset_id: str, res: str = "1k") -> bpy.types.Material:
    folder = kit.cache_dir / "polyhaven" / asset_id
    m = bpy.data.materials.new(name=f"ph_{asset_id}")
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if not folder.exists():
        return m
    for p in folder.glob(f"*_{res}.*"):
        nm = p.name.lower()
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(str(p), check_existing=True)
        if "diffuse" in nm:
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        elif "rough" in nm:
            tex.image.colorspace_settings.name = "Non-Color"
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Roughness"])
        elif "nor" in nm:
            tex.image.colorspace_settings.name = "Non-Color"
            nmap = nt.nodes.new("ShaderNodeNormalMap")
            nt.links.new(tex.outputs["Color"], nmap.inputs["Color"])
            nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    return m


def aim_at(obj: bpy.types.Object, target: Vector) -> None:
    direction = target - obj.location
    if direction.length < 1e-6:
        return
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _add_area(name: str, loc: tuple[float, float, float], target: tuple[float, float, float], energy: float, size: float, color: tuple[float, float, float]) -> None:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    ldata.size = size
    ldata.color = color
    lobj = bpy.data.objects.new(name, ldata)
    lobj.location = loc
    bpy.context.scene.collection.objects.link(lobj)
    aim_at(lobj, Vector(target))


def rig(name: str = "studio_3pt") -> None:
    for obj in list(bpy.data.objects):
        if obj.type == "LIGHT":
            bpy.data.objects.remove(obj, do_unlink=True)
    if name == "cold_scifi_interior":
        _add_area("Key_Cool", (2.5, -2.5, 2.8), (0, 0, 0.8), 180, 1.8, (0.72, 0.86, 1.0))
        _add_area("Fill_Teal", (-2.5, -1.5, 1.5), (0, 0, 0.8), 60, 2.2, (0.35, 0.72, 0.85))
        _add_area("Rim_Amber", (0.2, 2.8, 2.0), (0, 0, 0.8), 140, 1.0, (1.0, 0.58, 0.25))
    elif name == "black_hole_rim":
        _add_area("Rim_Accretion", (-3.5, 2.0, 2.2), (0, 0, 0.6), 420, 1.2, (1.0, 0.52, 0.22))
        _add_area("Fill_Void", (3.0, -2.5, 1.4), (0, 0, 0.6), 45, 3.0, (0.45, 0.62, 0.92))
    elif name == "videocall_backdrop":
        _add_area("Key_Console", (0.0, -1.8, 1.2), (0, 0.5, 1.1), 110, 1.2, (0.65, 0.88, 1.0))
        _add_area("Back_Warm", (1.6, 1.8, 2.2), (0, 0, 1.0), 130, 1.4, (1.0, 0.68, 0.38))
    else:
        _add_area("Key", (3.0, -3.0, 3.5), (0, 0, 0.5), 240, 2.0, (1.0, 0.96, 0.92))
        _add_area("Fill", (-3.0, -2.0, 2.0), (0, 0, 0.5), 90, 2.5, (0.82, 0.90, 1.0))
        _add_area("Rim", (0.0, 3.2, 2.5), (0, 0, 0.5), 160, 1.5, (1.0, 0.92, 0.85))


def hdri(kit: Any, asset_id: str, rotation: float = 0.0, strength: float = 1.0) -> None:
    folder = kit.cache_dir / "polyhaven" / asset_id
    files = list(folder.glob("*.exr")) + list(folder.glob("*.hdr")) if folder.exists() else []
    if not files:
        return
    world = bpy.context.scene.world or bpy.data.worlds.new("World")
    bpy.context.scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Strength"].default_value = strength
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.image = bpy.data.images.load(str(files[0]), check_existing=True)
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Rotation"].default_value = (0, 0, math.radians(rotation))
    tc = nt.nodes.new("ShaderNodeTexCoord")
    nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
    nt.links.new(mp.outputs["Vector"], env.inputs["Vector"])
    nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def cam(kit: Any, name: str, loc: tuple[float, float, float], look_at: tuple[float, float, float], lens: float, aspect: tuple[int, int]) -> bpy.types.Object:
    cdata = bpy.data.cameras.new(name=name)
    cdata.lens = lens
    cobj = bpy.data.objects.new(name, cdata)
    cobj.location = loc
    bpy.context.scene.collection.objects.link(cobj)
    aim_at(cobj, Vector(look_at))
    kit.cameras[name] = {"loc": list(loc), "look_at": list(look_at), "lens": lens, "aspect": list(aspect)}
    return cobj
