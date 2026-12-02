"""Headless Blender entry point: script-hash .blend caching, Cycles CPU setup, and op dispatch."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import random
import re
import sys
import traceback
from pathlib import Path
from typing import Any

import bpy

BLENDER_DIR = Path(__file__).resolve().parent
if str(BLENDER_DIR) not in sys.path:
    sys.path.insert(0, str(BLENDER_DIR))

import lint_ops  # noqa: E402
import look_ops  # noqa: E402
import render_ops  # noqa: E402


def configure_cycles_cpu(samples: int = 16) -> None:
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.render.threads_mode = "FIXED"
    sc.render.threads = 2
    sc.cycles.samples = samples
    sc.cycles.use_denoising = True
    try:
        sc.cycles.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    sc.cycles.seed = 42
    sc.cycles.use_animated_seed = False


def apply_runtime_profile(req: dict[str, Any]) -> None:
    """Low-memory profile: OIDN denoising is the big RAM spike (about 0.5-1 GB), so skip it on small hosts."""
    look_ops.set_profile(bool(req.get("lowcpu")))
    if not req.get("lowmem"):
        return
    sc = bpy.context.scene
    if sc.render.engine == "CYCLES":
        sc.cycles.use_denoising = False
        sc.cycles.use_auto_tile = False  # tiling writes a temp file to disk; a full small frame is cheaper
    sc.render.threads_mode = "FIXED"
    sc.render.threads = 1
    sc.render.use_persistent_data = False


def prune_stale_blends(blends_dir: Path, stem: str, keep_hash: str) -> None:
    """Each scene edit changes the hash; drop older cached .blend/manifest files for the same scene."""
    rx = re.compile(rf"{re.escape(stem)}_[0-9a-f]{{16}}\.(blend|blend1|manifest\.json)")
    for old in blends_dir.iterdir():
        if rx.fullmatch(old.name) and keep_hash not in old.name:
            old.unlink(missing_ok=True)


def compute_scene_hash(scene_path: Path, workspace: Path) -> str:
    h = hashlib.sha256()
    h.update(scene_path.read_bytes())
    kit_dir = workspace / "kit"
    if kit_dir.exists():
        for py in sorted(kit_dir.glob("*.py")):
            h.update(py.read_bytes())
    return h.hexdigest()[:16]


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def build_or_load_scene(req: dict[str, Any]) -> dict[str, Any]:
    workspace = Path(req["workspace"])
    cache_dir = Path(req["cache_dir"])
    scene_path = workspace / req["scene"]
    if str(workspace) not in sys.path:
        sys.path.insert(0, str(workspace))

    blends_dir = cache_dir / "blends"
    blends_dir.mkdir(parents=True, exist_ok=True)
    h = compute_scene_hash(scene_path, workspace)
    blend_file = blends_dir / f"{scene_path.stem}_{h}.blend"
    manifest_file = blends_dir / f"{scene_path.stem}_{h}.manifest.json"

    if blend_file.exists() and manifest_file.exists() and not req.get("force_rebuild"):
        bpy.ops.wm.open_mainfile(filepath=str(blend_file))
        return json.loads(manifest_file.read_text(encoding="utf-8"))

    clear_scene()
    random.seed(42)
    from kit import StudioKit

    kit = StudioKit(str(workspace), str(cache_dir))
    spec = importlib.util.spec_from_file_location("perigee_scene", str(scene_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import scene script: {scene_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if not hasattr(mod, "build"):
        raise RuntimeError(f"scene script {req['scene']} must define build(kit)")
    mod.build(kit)
    bpy.context.view_layer.update()

    manifest = kit.manifest()
    manifest["hash"] = h
    manifest["scene_name"] = scene_path.stem
    configure_cycles_cpu(16)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_file))
    manifest_file.write_text(json.dumps(manifest), encoding="utf-8")
    prune_stale_blends(blends_dir, scene_path.stem, h)
    return manifest


def main() -> None:
    argv = sys.argv
    if "--" not in argv:
        sys.exit(2)
    req_path = Path(argv[argv.index("--") + 1])
    req = json.loads(req_path.read_text(encoding="utf-8"))
    res_path = Path(req["result_path"])
    try:
        manifest = build_or_load_scene(req)
        apply_runtime_profile(req)
        op = req["op"]
        if op == "lint":
            out = lint_ops.run_lint(req, manifest)
        elif op.startswith("look_"):
            out = look_ops.run_look(op[5:], req, manifest)
        elif op == "render":
            out = render_ops.run_render(req, manifest)
        else:
            out = {"ok": False, "err": "bad_op", "msg": f"unknown blender op: {op}"}
    except Exception as exc:
        tb = traceback.format_exc().strip().splitlines()
        last = tb[-1] if tb else str(exc)
        frame = next((ln.strip() for ln in reversed(tb[:-1]) if ln.lstrip().startswith('File "')), "")
        out = {"ok": False, "err": "scene_error", "msg": f"{frame} | {last}"[:300]}
    res_path.write_text(json.dumps(out), encoding="utf-8")


if __name__ == "__main__":
    main()
