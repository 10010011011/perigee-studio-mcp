"""Blender Cycles CPU visual feedback: sheet, zoom, diff (+IoU & worst crop), cam, strip, and motion."""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any

import bpy
import numpy as np
from mathutils import Vector
from PIL import Image, ImageDraw


class TargetError(ValueError):
    """Raised when a look target does not name anything in the scene."""


def _meshes_under(obj: bpy.types.Object) -> list[bpy.types.Object]:
    out: list[bpy.types.Object] = []
    stack = [obj]
    while stack:
        o = stack.pop()
        if o.type == "MESH":
            out.append(o)
        stack.extend(o.children)
    return out


def _collection_meshes(col: bpy.types.Collection) -> list[bpy.types.Object]:
    seen: dict[str, bpy.types.Object] = {}
    for o in col.all_objects:
        for m in _meshes_under(o):
            seen[m.name] = m
    return list(seen.values())


def _resolve_target(name: str) -> tuple[list[bpy.types.Object], list[str]]:
    """Mesh objects for a target: object (with its children), collection, case-insensitive name, or substring match."""
    if not name:
        return [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_render], []
    objs, cols = bpy.data.objects, bpy.data.collections
    hits: list[tuple[str, list[bpy.types.Object]]] = []
    if name in objs:
        hits = [(name, _meshes_under(objs[name]))]
    elif name in cols:
        hits = [(name + "/", _collection_meshes(cols[name]))]
    else:
        low = name.lower()
        exact = [(o.name, _meshes_under(o)) for o in objs if o.name.lower() == low]
        exact += [(c.name + "/", _collection_meshes(c)) for c in cols if c.name.lower() == low]
        if exact:
            hits = exact
        else:
            hits = [(o.name, _meshes_under(o)) for o in objs if low in o.name.lower() and not o.name.startswith("_")]
            hits += [(c.name + "/", _collection_meshes(c)) for c in cols if low in c.name.lower()]
    meshes: dict[str, bpy.types.Object] = {}
    for _, ms in hits:
        for m in ms:
            meshes[m.name] = m
    if not meshes:
        avail = sorted({o.name for o in objs if o.type == "MESH" and not o.name.startswith("_")} | {c.name + "/" for c in cols})
        raise TargetError(f"no object or collection matches '{name}'. available: {', '.join(avail[:30])}")
    return list(meshes.values()), [h[0] for h in hits][:8]


def _bounds_of(objs: list[bpy.types.Object]) -> tuple[Vector, Vector]:
    if not objs:
        return Vector((-1, -1, 0)), Vector((1, 1, 1))
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return mn, mx


def _scene_bounds(target_name: str = "") -> tuple[Vector, Vector]:
    return _bounds_of(_resolve_target(target_name)[0])


def _fit_distance(radius: float, lens: float, sensor: float = 36.0, margin: float = 1.15) -> float:
    """Camera distance at which a sphere of `radius` fits the (square) frame for the given lens."""
    half = math.atan((sensor * 0.5) / max(1.0, lens))
    return radius / math.sin(half) * margin


def _aim(cam: bpy.types.Object, target: Vector) -> None:
    d = target - cam.location
    if d.length > 1e-6:
        cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def _apply_clay_override(enable: bool) -> None:
    vl = bpy.context.view_layer
    if enable:
        m = bpy.data.materials.get("_StudioClay") or bpy.data.materials.new("_StudioClay")
        m.use_nodes = True
        bsdf = m.node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = (0.68, 0.70, 0.73, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.65
        vl.material_override = m
        if not any(o.type == "LIGHT" for o in bpy.data.objects):
            ld = bpy.data.lights.new("_ClayKey", type="SUN")
            ld.energy = 3.0
            lo = bpy.data.objects.new("_ClayKey", ld)
            lo.rotation_euler = (0.8, 0.2, 0.6)
            bpy.context.scene.collection.objects.link(lo)
    else:
        vl.material_override = None


PROFILE = {"lowcpu": False}


def set_profile(lowcpu: bool) -> None:
    PROFILE["lowcpu"] = lowcpu


def _render_view(cam: bpy.types.Object, out_path: Path, w: int, h: int, samples: int = 16, transparent: bool = False) -> None:
    if PROFILE["lowcpu"]:
        samples = max(4, samples // 2)  # tiny CPU quota: halve the sampling for quick looks
    sc = bpy.context.scene
    sc.camera = cam
    sc.render.resolution_x = w
    sc.render.resolution_y = h
    sc.render.resolution_percentage = 100
    sc.cycles.samples = samples
    sc.render.film_transparent = transparent
    sc.render.image_settings.file_format = "PNG"
    sc.render.filepath = str(out_path)
    bpy.ops.render.render(write_still=True)


def _temp_cam(name: str, loc: Vector, target: Vector, lens: float = 38.0) -> bpy.types.Object:
    cd = bpy.data.cameras.new(name)
    cd.lens = lens
    dist = max(1e-3, (loc - target).length)
    cd.clip_start = max(0.0005, dist * 0.02)
    cd.clip_end = max(100.0, dist * 20.0)
    co = bpy.data.objects.new(name, cd)
    co.location = loc
    bpy.context.scene.collection.objects.link(co)
    _aim(co, target)
    return co


def _draw_label(im: Image.Image, text: str) -> Image.Image:
    draw = ImageDraw.Draw(im)
    draw.rectangle([4, 4, 8 + len(text) * 7, 22], fill=(15, 23, 42))
    draw.text((8, 7), text, fill=(241, 245, 249))
    return im


def _run_sheet(req: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    t0 = time.time()
    _apply_clay_override(req.get("shade", "clay") == "clay")
    mn, mx = _scene_bounds(req.get("target", ""))
    ctr = (mn + mx) * 0.5
    rad = max(0.02, (mx - mn).length * 0.5)
    dist = rad * 2.7
    views = [
        ("Front", ctr + Vector((0, -dist, 0))),
        ("Side", ctr + Vector((dist, 0, 0))),
        ("Top", ctr + Vector((0, -0.01, dist))),
        ("3/4", ctr + Vector((dist * 0.72, -dist * 0.72, dist * 0.52))),
    ]
    panels: list[Image.Image] = []
    for label, loc in views:
        c = _temp_cam(f"_Sheet_{label}", loc, ctr)
        p = out_dir / f"panel_{label.replace('/', '_')}.png"
        _render_view(c, p, 384, 384, samples=16)
        im = Image.open(p).convert("RGB")
        if req.get("overlays", True):
            _draw_label(im, label)
        panels.append(im)
    sheet = Image.new("RGB", (768, 768), (12, 16, 24))
    for idx, im in enumerate(panels):
        sheet.paste(im, ((idx % 2) * 384, (idx // 2) * 384))
    out = out_dir / "sheet.jpg"
    sheet.save(out, format="JPEG", quality=75)
    return {"ok": True, "op": "sheet", "shade": req.get("shade", "clay"), "sec": round(time.time() - t0, 1), "preview_path": str(out)}


def _run_zoom(req: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    t0 = time.time()
    bpy.context.scene.frame_set(int(req.get("frame", 1)))
    _apply_clay_override(req.get("shade", "full") == "clay")
    target = req.get("target", "")
    meshes, matched = _resolve_target(target)
    mn, mx = _bounds_of(meshes)
    ctr = (mn + mx) * 0.5
    rad = max(0.01, (mx - mn).length * 0.5)
    cam = bpy.data.objects.get(req.get("cam", "")) if req.get("cam") else None
    lens = cam.data.lens if cam is not None else 50.0
    sensor = cam.data.sensor_width if cam is not None else 36.0
    dist = _fit_distance(rad, lens, sensor)
    if cam is None:
        direction = Vector((1.6, -1.8, 0.9)).normalized()
        cam = _temp_cam("_ZoomCam", ctr + direction * dist, ctr, lens=lens)
    else:
        direction = cam.location - ctr
        direction = direction.normalized() if direction.length > 1e-6 else Vector((1.6, -1.8, 0.9)).normalized()
        cam.location = ctr + direction * dist
        cam.data.clip_start = max(0.0005, dist * 0.02)
        cam.data.clip_end = max(cam.data.clip_end, dist * 20.0)
        _aim(cam, ctr)
    out = out_dir / "zoom.png"
    _render_view(cam, out, 640, 640, samples=24)
    size = mx - mn
    res: dict[str, Any] = {
        "ok": True, "op": "zoom", "target": target or "all", "size_m": [round(size.x, 3), round(size.y, 3), round(size.z, 3)],
        "sec": round(time.time() - t0, 1), "preview_path": str(out),
    }
    if matched:
        res["matched"] = matched
    return res


def _run_cam(req: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    t0 = time.time()
    bpy.context.scene.frame_set(int(req.get("frame", 1)))
    _apply_clay_override(req.get("shade", "full") == "clay")
    cname = req.get("cam", "")
    cam = bpy.data.objects.get(cname) if cname else next((o for o in bpy.data.objects if o.type == "CAMERA"), None)
    if cam is None:
        mn, mx = _scene_bounds()
        ctr = (mn + mx) * 0.5
        rad = max(0.3, (mx - mn).length * 0.5)
        cam = _temp_cam("_AutoCam", ctr + Vector((rad * 2.0, -rad * 2.0, rad * 1.2)), ctr)
    out = out_dir / "cam.png"
    _render_view(cam, out, 768, 432, samples=16)
    return {"ok": True, "op": "cam", "cam": cam.name, "sec": round(time.time() - t0, 1), "preview_path": str(out)}


def _run_diff(req: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    t0 = time.time()
    bpy.context.scene.frame_set(int(req.get("frame", 1)))
    _apply_clay_override(req.get("shade", "full") == "clay")
    ref_img = Image.open(Path(req["workspace"]) / req["ref_path"]).convert("RGBA")
    rw, rh = ref_img.size
    scale = min(1.0, 512.0 / max(rw, rh))
    w, h = max(64, int(rw * scale)), max(64, int(rh * scale))
    ref_r = ref_img.resize((w, h), Image.Resampling.LANCZOS)

    cname = req.get("cam", "")
    cam = bpy.data.objects.get(cname) if cname else next((o for o in bpy.data.objects if o.type == "CAMERA"), None)
    if cam is None:
        mn, mx = _scene_bounds()
        ctr = (mn + mx) * 0.5
        rad = max(0.3, (mx - mn).length * 0.5)
        cam = _temp_cam("_DiffCam", ctr + Vector((0, -rad * 2.5, rad * 0.5)), ctr)
    ren_path = out_dir / "diff_render.png"
    _render_view(cam, ren_path, w, h, samples=16, transparent=True)
    ren_img = Image.open(ren_path).convert("RGBA")

    # Compute silhouette masks & IoU
    ren_arr = np.array(ren_img)
    ref_arr = np.array(ref_r)
    m_ren = ren_arr[:, :, 3] > 20
    if ref_arr[:, :, 3].min() < 245:
        m_ref = ref_arr[:, :, 3] > 20
    else:
        # Edge/foreground heuristic from corner background color
        bg = ref_arr[0, 0, :3].astype(np.float32)
        dist_bg = np.linalg.norm(ref_arr[:, :, :3].astype(np.float32) - bg, axis=2)
        m_ref = dist_bg > 25.0

    inter = int(np.logical_and(m_ren, m_ref).sum())
    union = int(np.logical_or(m_ren, m_ref).sum())
    iou = round(inter / max(1, union), 3)

    def _centroid(m: np.ndarray) -> tuple[float, float]:
        ys, xs = np.where(m)
        return (float(xs.mean()) / w, float(ys.mean()) / h) if len(xs) else (0.5, 0.5)

    c_ren, c_ref = _centroid(m_ren), _centroid(m_ref)
    offset = [round(c_ren[0] - c_ref[0], 3), round(c_ren[1] - c_ref[1], 3)]
    scale_ratio = round(math.sqrt(max(1, int(m_ren.sum())) / max(1, int(m_ref.sum()))), 3)

    # Worst-matching 4x4 grid cell crop
    err_map = np.logical_xor(m_ren, m_ref).astype(np.float32)
    gw, gh = max(1, w // 4), max(1, h // 4)
    best_cell, best_score = (0, 0), -1.0
    for gy in range(4):
        for gx in range(4):
            score = float(err_map[gy * gh : (gy + 1) * gh, gx * gw : (gx + 1) * gw].mean())
            if score > best_score:
                best_score = score
                best_cell = (gx, gy)
    cx0, cy0 = best_cell[0] * gw, best_cell[1] * gh
    worst_crop = ren_img.convert("RGB").crop((cx0, cy0, min(w, cx0 + gw * 2), min(h, cy0 + gh * 2))).resize((w // 2, h // 2))

    if req.get("diff_mode") == "overlay":
        comp = Image.blend(ref_r.convert("RGB"), ren_img.convert("RGB"), 0.5)
        _draw_label(comp, f"Overlay IoU={iou}")
    else:
        comp = Image.new("RGB", (w * 2, h), (15, 20, 30))
        comp.paste(_draw_label(ref_r.convert("RGB"), "Ref"), (0, 0))
        comp.paste(_draw_label(ren_img.convert("RGB"), f"Render IoU={iou}"), (w, 0))
    comp.paste(_draw_label(worst_crop, "Worst"), (0, h - worst_crop.size[1]))

    out = out_dir / "diff.jpg"
    comp.save(out, format="JPEG", quality=75)
    return {
        "ok": True, "op": "diff", "iou": iou, "centroid_offset": offset, "scale_ratio": scale_ratio,
        "worst_cell": list(best_cell), "sec": round(time.time() - t0, 1), "preview_path": str(out),
    }


def _run_strip(req: dict[str, Any], manifest: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    t0 = time.time()
    _apply_clay_override(req.get("shade", "clay") == "clay")
    clip = manifest.get("clips", {}).get(req.get("clip", ""), {"start": 1, "end": 24})
    s, e = int(clip["start"]), int(clip["end"])
    n = max(2, min(int(req.get("frames", 6)), 8))
    sample_frames = [round(s + (e - s) * i / max(1, n - 1)) for i in range(n)]
    cam = bpy.data.objects.get(req.get("cam", "")) or next((o for o in bpy.data.objects if o.type == "CAMERA"), None)
    if cam is None:
        mn, mx = _scene_bounds()
        ctr = (mn + mx) * 0.5
        rad = max(0.3, (mx - mn).length * 0.5)
        cam = _temp_cam("_StripCam", ctr + Vector((rad * 2.0, -rad * 2.0, rad * 1.0)), ctr)
    pw, ph = 256, 256
    cols = min(4, n)
    rows = math.ceil(n / cols)
    strip = Image.new("RGB", (cols * pw, rows * ph), (12, 16, 24))
    for idx, f in enumerate(sample_frames):
        bpy.context.scene.frame_set(f)
        fp = out_dir / f"strip_{f}.png"
        _render_view(cam, fp, pw, ph, samples=12)
        im = _draw_label(Image.open(fp).convert("RGB"), f"F{f}")
        strip.paste(im, ((idx % cols) * pw, (idx // cols) * ph))
    out = out_dir / "strip.jpg"
    strip.save(out, format="JPEG", quality=72)
    return {"ok": True, "op": "strip", "frames": sample_frames, "sec": round(time.time() - t0, 1), "preview_path": str(out)}


def _run_motion(req: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    clip = manifest.get("clips", {}).get(req.get("clip", ""), {"start": 1, "end": 24, "fps": 12})
    s, e, fps = int(clip["start"]), int(clip["end"]), int(clip.get("fps", 12))
    n = max(3, min(int(req.get("frames", 8)), 16))
    sample_frames = [round(s + (e - s) * i / max(1, n - 1)) for i in range(n)]
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and not o.hide_render]
    tracks: dict[str, list[dict[str, Any]]] = {o.name: [] for o in meshes}

    for f in sample_frames:
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        for o in meshes:
            loc = o.matrix_world.to_translation()
            rot = o.matrix_world.to_euler()
            tracks[o.name].append({
                "f": f,
                "pos": [round(loc.x, 3), round(loc.y, 3), round(loc.z, 3)],
                "rot_deg": [round(math.degrees(rot.x), 1), round(math.degrees(rot.y), 1), round(math.degrees(rot.z), 1)],
            })

    report: list[dict[str, Any]] = []
    for name, pts in tracks.items():
        peak_speed = 0.0
        for i in range(1, len(pts)):
            dt = max(1, pts[i]["f"] - pts[i - 1]["f"]) / float(fps)
            d = (Vector(pts[i]["pos"]) - Vector(pts[i - 1]["pos"])).length
            peak_speed = max(peak_speed, d / dt)
        seam_pos = (Vector(pts[-1]["pos"]) - Vector(pts[0]["pos"])).length
        report.append({"name": name, "peak_mps": round(peak_speed, 3), "loop_seam_m": round(seam_pos, 4), "samples": pts[:6]})

    return {"ok": True, "op": "motion", "clip": req.get("clip", "default"), "frames": sample_frames, "objects": report}


def run_look(mode: str, req: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    out_dir = Path(req["cache_dir"]) / "look_tmp"
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        return _dispatch_look(mode, req, manifest, out_dir)
    except TargetError as exc:
        return {"ok": False, "err": "bad_target", "msg": str(exc)[:400], "fix": "pass an object or collection name from the list, or leave target empty for the whole scene"}


def _dispatch_look(mode: str, req: dict[str, Any], manifest: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    if mode == "sheet":
        return _run_sheet(req, out_dir)
    if mode == "zoom":
        return _run_zoom(req, out_dir)
    if mode == "cam":
        return _run_cam(req, out_dir)
    if mode == "diff":
        return _run_diff(req, out_dir)
    if mode == "strip":
        return _run_strip(req, manifest, out_dir)
    if mode == "motion":
        return _run_motion(req, manifest)
    return {"ok": False, "err": "bad_look_op", "msg": f"unknown look op: {mode}"}
