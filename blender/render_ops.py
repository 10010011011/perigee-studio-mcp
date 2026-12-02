"""Final Cycles CPU + OIDN 2D plate renderer, compositor looks, safe zones, passes, and animated clips/atlases."""
from __future__ import annotations

import json
import math
import subprocess
import time
from pathlib import Path
from typing import Any

import bpy
from PIL import Image, ImageDraw

RES_PRESETS: dict[str, tuple[int, int]] = {
    "plate_hd": (1920, 1080),
    "plate_mobile": (1280, 720),
    "square_512": (512, 512),
    "portrait_comms": (720, 960),
}


def _apply_compositor_look(look_name: str) -> None:
    sc = bpy.context.scene
    sc.use_nodes = True
    nt = sc.node_tree
    nt.nodes.clear()
    rl = nt.nodes.new("CompositorNodeRLayers")
    comp = nt.nodes.new("CompositorNodeComposite")
    last = rl.outputs["Image"]

    if look_name in ("cold_scifi", "hot_alert", "cockpit_glow"):
        glare = nt.nodes.new("CompositorNodeGlare")
        glare.glare_type = "FOG_GLOW"
        glare.quality = "MEDIUM"
        glare.threshold = 0.85 if look_name == "cockpit_glow" else 1.0
        glare.mix = 0.0
        nt.links.new(last, glare.inputs["Image"])
        last = glare.outputs["Image"]

        cb = nt.nodes.new("CompositorNodeColorBalance")
        cb.correction_method = "LIFT_GAMMA_GAIN"
        if look_name == "cold_scifi":
            cb.lift = (0.94, 0.98, 1.04)
            cb.gain = (0.92, 1.00, 1.08)
        elif look_name == "hot_alert":
            cb.lift = (1.05, 0.94, 0.90)
            cb.gain = (1.12, 0.95, 0.88)
        else:
            cb.lift = (0.95, 0.98, 1.03)
            cb.gain = (1.06, 0.99, 0.93)
        nt.links.new(last, cb.inputs["Image"])
        last = cb.outputs["Image"]

    nt.links.new(last, comp.inputs["Image"])


def _draw_safe_zone_guide(plate_path: Path, guide_path: Path, zones: dict[str, Any]) -> None:
    im = Image.open(plate_path).convert("RGB")
    w, h = im.size
    draw = ImageDraw.Draw(im)
    hud = zones.get("hud", [0.05, 0.05, 0.95, 0.95])
    ch = zones.get("character", [0.55, 0.15, 0.95, 0.95])
    draw.rectangle([hud[0] * w, hud[1] * h, hud[2] * w, hud[3] * h], outline=(56, 189, 248), width=3)
    draw.rectangle([ch[0] * w, ch[1] * h, ch[2] * w, ch[3] * h], outline=(251, 146, 60), width=4)
    draw.text((int(ch[0] * w) + 8, int(ch[1] * h) + 8), "2D CHARACTER ZONE", fill=(251, 146, 60))
    im.save(guide_path, format="PNG")


def _pack_sprite_atlas(frame_paths: list[Path], out_dir: Path, stem: str, fps: int, use_png: bool) -> dict[str, Any]:
    imgs = [Image.open(p).convert("RGBA") for p in frame_paths]
    fw, fh = imgs[0].size
    cols = math.ceil(math.sqrt(len(imgs)))
    rows = math.ceil(len(imgs) / cols)
    atlas = Image.new("RGBA", (cols * fw, rows * fh), (0, 0, 0, 0))
    meta_frames = []
    for idx, im in enumerate(imgs):
        x, y = (idx % cols) * fw, (idx // cols) * fh
        atlas.paste(im, (x, y))
        meta_frames.append({"i": idx, "x": x, "y": y, "w": fw, "h": fh})
    ext = "png" if use_png else "webp"
    atlas_path = out_dir / f"{stem}_atlas.{ext}"
    atlas.save(atlas_path, format="PNG" if use_png else "WEBP", quality=88)
    json_path = out_dir / f"{stem}_atlas.json"
    json_path.write_text(json.dumps({"fps": fps, "w": fw, "h": fh, "cols": cols, "rows": rows, "frames": meta_frames}), encoding="utf-8")
    return {"atlas": str(atlas_path), "atlas_json": str(json_path)}


def _parse_res(preset: str) -> tuple[int, int]:
    if preset in RES_PRESETS:
        return RES_PRESETS[preset]
    if "x" in preset.lower():
        a, b = preset.lower().split("x", 1)
        return max(64, int(a)), max(64, int(b))
    return RES_PRESETS["plate_mobile"]


def run_render(req: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    t0 = time.time()
    ws = Path(req["workspace"])
    scene_name = manifest.get("scene_name", Path(req["scene"]).stem)
    w, h = _parse_res(req.get("preset", "plate_mobile"))
    low = bool(req.get("lowmem"))
    max_side = int(req.get("max_side") or 0)
    if low and max_side and max(w, h) > max_side:
        k = max_side / float(max(w, h))
        w, h = max(2, int(w * k) // 2 * 2), max(2, int(h * k) // 2 * 2)
    samples = int(req.get("samples", 48))
    look = req.get("look") or manifest.get("look", "clean_studio")
    transparent = bool(req.get("transparent", False))
    passes = req.get("passes", [])

    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.render.threads_mode = "FIXED"
    sc.render.threads = 1 if low else 2
    sc.cycles.samples = samples
    sc.cycles.use_denoising = not low
    sc.cycles.seed = 42
    sc.cycles.use_animated_seed = False
    sc.render.resolution_x = w
    sc.render.resolution_y = h
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = transparent
    _apply_compositor_look(look)

    all_cams = [o for o in bpy.data.objects if o.type == "CAMERA"]
    if not all_cams:
        return {"ok": False, "err": "no_camera", "msg": "scene has no cameras", "fix": "add kit.cam(...) in build(kit)"}
    req_cam = req.get("cam", "all")
    cams = all_cams if req_cam == "all" else [o for o in all_cams if o.name == req_cam]
    if not cams:
        return {"ok": False, "err": "no_camera", "msg": f"camera '{req_cam}' not found"}

    clip_name = req.get("clip", "")
    frame_range = req.get("frame_range", "")

    # Animated clip rendering (single Blender process, resumable frame skipping)
    if clip_name or frame_range:
        clip_cfg = manifest.get("clips", {}).get(clip_name, {"start": 1, "end": 24, "fps": 12})
        if frame_range and "-" in frame_range:
            s_f, e_f = [int(x) for x in frame_range.split("-", 1)]
        else:
            s_f, e_f = int(clip_cfg["start"]), int(clip_cfg["end"])
        every = max(1, int(req.get("every", 1)))
        fps = int(req.get("fps", clip_cfg.get("fps", 12)))
        cam = cams[0]
        sc.camera = cam
        out_dir = ws / "plates" / scene_name / (clip_name or cam.name)
        out_dir.mkdir(parents=True, exist_ok=True)

        frame_list = list(range(s_f, e_f + 1, every))
        frame_paths: list[Path] = []
        skipped = 0
        for idx, f in enumerate(frame_list):
            print(f"@@P {round((idx + 0.1) / max(1, len(frame_list)), 3)} frame {idx+1}/{len(frame_list)}", flush=True)
            fp = out_dir / f"frame_{f:04d}.png"
            if fp.exists() and fp.stat().st_size > 0:
                skipped += 1
            else:
                sc.frame_set(f)
                sc.render.image_settings.file_format = "PNG"
                sc.render.filepath = str(fp)
                bpy.ops.render.render(write_still=True)
            frame_paths.append(fp)

        pkg_out: dict[str, Any] = {}
        pkg = req.get("package", "atlas")
        if pkg == "atlas" and frame_paths:
            packed = _pack_sprite_atlas(frame_paths, out_dir, clip_name or cam.name, fps, use_png=transparent)
            pkg_out = {k: str(Path(v).relative_to(ws).as_posix()) for k, v in packed.items()}
        elif pkg == "webp" and frame_paths:
            anim_p = out_dir / f"{clip_name or cam.name}.webp"
            imgs = [Image.open(p).convert("RGBA") for p in frame_paths]
            imgs[0].save(anim_p, format="WEBP", save_all=True, append_images=imgs[1:], duration=int(1000 / fps), loop=0)
            pkg_out = {"animated_webp": str(anim_p.relative_to(ws).as_posix())}
        elif pkg in ("mp4", "webm") and frame_paths:
            vid_p = out_dir / f"{clip_name or cam.name}.{pkg}"
            ffmpeg = req.get("ffmpeg", "ffmpeg")
            cmd = [ffmpeg, "-y", "-framerate", str(fps), "-pattern_type", "glob", "-i", str(out_dir / "frame_*.png"), "-pix_fmt", "yuv420p", str(vid_p)]
            subprocess.run(cmd, capture_output=True, timeout=120)
            if vid_p.exists():
                pkg_out = {"video": str(vid_p.relative_to(ws).as_posix())}

        return {
            "ok": True,
            "scene": scene_name,
            "clip": clip_name or "range",
            "frames": len(frame_paths),
            "skipped": skipped,
            "res": f"{w}x{h}",
            "sec": round(time.time() - t0, 1),
            "dir": str(out_dir.relative_to(ws).as_posix()),
            **pkg_out,
        }

    # Still plate rendering
    out_dir = ws / "plates" / scene_name
    out_dir.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    guides: list[str] = []
    for cidx, cam in enumerate(cams):
        print(f"@@P {round((cidx + 0.1) / max(1, len(cams)), 3)} cam {cam.name}", flush=True)
        sc.camera = cam
        raw_png = out_dir / f"{cam.name}.png"
        sc.render.image_settings.file_format = "PNG"
        sc.render.filepath = str(raw_png)
        bpy.ops.render.render(write_still=True)

        if transparent or passes:
            final_path = raw_png
        else:
            final_path = out_dir / f"{cam.name}.webp"
            with Image.open(raw_png) as im:
                im.convert("RGB").save(final_path, format="WEBP", quality=90)
            raw_png.unlink(missing_ok=True)
        saved.append(str(final_path.relative_to(ws).as_posix()))

        if req.get("safe_zone"):
            gpath = out_dir / f"{cam.name}_safezone.png"
            _draw_safe_zone_guide(final_path, gpath, manifest.get("safe_zones", {}).get(cam.name, {}))
            guides.append(str(gpath.relative_to(ws).as_posix()))

    return {
        "ok": True,
        "scene": scene_name,
        "plates": saved,
        **({"safe_zones": guides} if guides else {}),
        "res": f"{w}x{h}",
        "samples": samples,
        **({"lowmem": "denoise off, size capped (small host)"} if low else {}),
        "look": look,
        "sec": round(time.time() - t0, 1),
    }
