"""Blender studio MCP tools: lint, look, render with live @@P progress streaming and Poly Haven auto-prefetch."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

import httpx
from PIL import Image as PILImage

from .config import (
    BLENDER_BIN,
    BLENDER_DIR,
    BLENDER_TIMEOUT_S,
    CACHE_DIR,
    FFMPEG_BIN,
    HEALTH,
    LOWCPU,
    LOWMEM,
    LOWMEM_MAX_SIDE,
    QUICK_LINT_TIMEOUT_S,
    REFS_FILE,
    WORKSPACE_DIR,
    blender_data_cap_mb,
    blender_rss_cap_mb,
    proc_mem_mb,
    enforce_cache_lru,
    load_budgets,
    scrubbed_env,
)
from .git_ops import schedule_autosave
from .jobs import JOBS
from .render_remote import remote_ready, run_remote_render
from .utils import compact_json, err_json, format_last_traceback, rel_str, safe_path

RUNNER_SCRIPT = BLENDER_DIR / "runner.py"
PROGRESS_RX = re.compile(r"^@@P\s+([0-9.]+)\s*(.*)$")
POLYHAVEN_REF_RX = re.compile(r"(?:ph_mat|hdri)\(\s*['\"]([A-Za-z0-9_\-]+)['\"]")


def _require_blender() -> str | None:
    st = HEALTH.components.get("blender")
    if not st or not st.ok:
        return err_json("blender_missing", "Blender is not available in this container", "check /health and Dockerfile Blender install")
    return None


def _prefetch_polyhaven_sync(scene_rel: str) -> None:
    """Best-effort auto-prefetch of Poly Haven assets referenced in scene scripts before launching Blender."""
    try:
        txt = (WORKSPACE_DIR / scene_rel).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return
    ids = set(POLYHAVEN_REF_RX.findall(txt))
    if not ids:
        return
    headers = {"User-Agent": "PERIGEE-Studio-MCP/2.2"}
    for aid in ids:
        dest = CACHE_DIR / "polyhaven" / aid
        if dest.exists() and any(dest.iterdir()):
            continue
        try:
            dest.mkdir(parents=True, exist_ok=True)
            with httpx.Client(timeout=30, follow_redirects=True, headers=headers) as client:
                files = client.get(f"https://api.polyhaven.com/files/{aid}").json()
                if "hdri" in files and "1k" in files["hdri"]:
                    fmt = "exr" if "exr" in files["hdri"]["1k"] else next(iter(files["hdri"]["1k"]))
                    out = dest / f"{aid}_1k.{fmt}"
                    out.write_bytes(client.get(files["hdri"]["1k"][fmt]["url"]).content)
                else:
                    for mk in ("Diffuse", "Rough", "nor_gl"):
                        if mk in files and "1k" in files[mk]:
                            fmt = "jpg" if "jpg" in files[mk]["1k"] else next(iter(files[mk]["1k"]))
                            out = dest / f"{aid}_{mk}_1k.{fmt}"
                            out.write_bytes(client.get(files[mk]["1k"][fmt]["url"]).content)
        except Exception:
            pass


_BLENDER_SEM = threading.Semaphore(1)


def _proc_rss_mb(pid: int) -> int:
    return proc_mem_mb(pid)


OOM_RX = re.compile(r"out of memory|bad_alloc|MemoryError|cannot allocate", re.I)
LOOK_SYNC_WAIT_S = 25


def _run_blender_sync(
    payload: dict[str, Any],
    timeout: int = BLENDER_TIMEOUT_S,
    progress_cb: Callable[[float, str, float | None], None] | None = None,
) -> dict[str, Any]:
    """One Blender process at a time: two at once is the quickest way to run out of RAM on a small host."""
    if not _BLENDER_SEM.acquire(timeout=max(1, timeout)):
        return {"ok": False, "err": "timeout", "msg": "Blender is busy with another job", "fix": "retry shortly or use an async job"}
    try:
        return _run_blender_locked(payload, timeout, progress_cb)
    finally:
        _BLENDER_SEM.release()


def _run_blender_locked(
    payload: dict[str, Any],
    timeout: int,
    progress_cb: Callable[[float, str, float | None], None] | None,
) -> dict[str, Any]:
    if payload.get("scene"):
        _prefetch_polyhaven_sync(payload["scene"])
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = f"{int(time.time()*1000)}_{os.getpid()}"
    req_file = CACHE_DIR / f"req_{stamp}.json"
    res_file = CACHE_DIR / f"res_{stamp}.json"
    payload["workspace"] = str(WORKSPACE_DIR)
    payload["cache_dir"] = str(CACHE_DIR)
    payload["budgets"] = load_budgets()
    payload["result_path"] = str(res_file)
    payload.setdefault("lowmem", LOWMEM)
    payload.setdefault("lowcpu", LOWCPU)
    payload.setdefault("max_side", LOWMEM_MAX_SIDE)
    req_file.write_text(json.dumps(payload), encoding="utf-8")

    t0 = time.monotonic()
    cmd = [
        BLENDER_BIN, "-b", "--factory-startup", "-noaudio", "-t", "1" if payload["lowmem"] else "2",
        "--python-exit-code", "1", "--python", str(RUNNER_SCRIPT), "--", str(req_file),
    ]
    cap = blender_data_cap_mb()  # optional hard cap (BLENDER_MEM_CAP_MB), normally unset
    prlimit = shutil.which("prlimit")
    if cap and prlimit:
        cmd = [prlimit, f"--data={cap * 1024 * 1024}", "--", *cmd]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=scrubbed_env())
    # watchdog: kill Blender (not the server) if its resident memory nears the container limit
    rss_cap = blender_rss_cap_mb()
    oom_flag = threading.Event()
    stop_watch = threading.Event()
    peak = [0]

    def _watch() -> None:
        while not stop_watch.wait(0.1):
            if proc.poll() is not None:
                return
            rss = _proc_rss_mb(proc.pid)
            peak[0] = max(peak[0], rss)
            if rss_cap and rss > rss_cap:
                oom_flag.set()
                proc.kill()
                return

    if rss_cap:
        threading.Thread(target=_watch, daemon=True).start()
    lines: list[str] = []
    try:
        assert proc.stdout is not None
        for raw in proc.stdout:
            ln = raw.rstrip()
            m = PROGRESS_RX.match(ln)
            if m and progress_cb:
                pct = float(m.group(1))
                elapsed = time.monotonic() - t0
                eta = (elapsed / pct - elapsed) if pct > 0.05 else None
                progress_cb(pct, m.group(2), eta)
            else:
                lines.append(ln)
                if len(lines) > 80:
                    lines.pop(0)
            if time.monotonic() - t0 > timeout:
                proc.kill()
                return {"ok": False, "err": "timeout", "msg": f"Blender exceeded {timeout}s", "fix": "use async job or lower samples"}
        proc.wait(timeout=10)
        if res_file.exists():
            return json.loads(res_file.read_text(encoding="utf-8"))
        tail = "\n".join(lines)
        if oom_flag.is_set() or proc.returncode in (-9, -11, -6) or OOM_RX.search(tail):
            return {
                "ok": False, "err": "oom",
                "msg": f"Blender needed more than {rss_cap or cap or '?'} MB (peak {peak[0]} MB)",
                "fix": "use a smaller preset, fewer samples, or render(remote=true)",
            }
        msg = format_last_traceback(tail) or " | ".join(lines[-3:])[:300]
        return {"ok": False, "err": "blender_failed", "msg": msg, "fix": "check scene script syntax"}
    finally:
        stop_watch.set()
        if proc.poll() is None:
            proc.kill()
        req_file.unlink(missing_ok=True)
        res_file.unlink(missing_ok=True)
        enforce_cache_lru()


def compress_preview_jpeg(img_path: Path, max_side: int = 1024, quality: int = 70, crop: tuple[int, int, int, int] | None = None) -> bytes:
    with PILImage.open(img_path) as im:
        rgb = im.convert("RGB")
        if crop:
            rgb = rgb.crop(crop)
        w, h = rgb.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), PILImage.Resampling.LANCZOS)
        buf = BytesIO()
        rgb.save(buf, format="JPEG", quality=quality, optimize=True)
        return buf.getvalue()


def quick_lint_hook(scene_rel: str) -> str:
    st = HEALTH.components.get("blender")
    if not st or not st.ok:
        return "lint_skipped:blender_unavailable"
    res = _run_blender_sync({"op": "lint", "scene": scene_rel, "asset_type": "prop"}, timeout=QUICK_LINT_TIMEOUT_S)
    if res.get("ok"):
        return f"lint_ok:tris={res.get('tris',0)} floats={len(res.get('floating',[]))} overlaps={len(res.get('overlaps',[]))}"
    if res.get("err") == "timeout":
        rec = JOBS.submit("lint", _async_lint, {"scene": scene_rel, "asset_type": "prop"}, uses_blender=True)
        return f"lint_queued:{rec.id}"
    return f"lint_err:{res.get('msg','')[:120]}"


async def _async_lint(params: dict[str, Any], progress: Any) -> dict[str, Any]:
    progress(0.15, "running blender lint")
    return await asyncio.to_thread(_run_blender_sync, {"op": "lint", **params}, BLENDER_TIMEOUT_S, progress)


async def tool_lint(scene: str, asset_type: str = "prop", export_glb: str = "", async_job: bool = False) -> str:
    if err := _require_blender():
        return err
    try:
        sc_rel = rel_str(safe_path(scene, allow_missing=False))
        out_glb = rel_str(safe_path(export_glb)) if export_glb else ""
    except Exception as exc:
        return err_json("bad_path", str(exc))
    params = {"scene": sc_rel, "asset_type": asset_type, "export_glb": out_glb}
    if async_job:
        rec = JOBS.submit("lint", _async_lint, params, uses_blender=True)
        return compact_json({"ok": True, "job_id": rec.id, "state": rec.state})
    res = await asyncio.to_thread(_run_blender_sync, {"op": "lint", **params}, QUICK_LINT_TIMEOUT_S)
    if res.get("err") == "timeout":
        rec = JOBS.submit("lint", _async_lint, params, uses_blender=True)
        return compact_json({"ok": True, "job_id": rec.id, "note": "lint >20s, moved to async job"})
    if out_glb and res.get("ok"):
        schedule_autosave()
    return compact_json(res)


def _load_refs() -> dict[str, Any]:
    if not REFS_FILE.exists():
        return {}
    try:
        return json.loads(REFS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_refs(refs: dict[str, Any]) -> None:
    REFS_FILE.parent.mkdir(parents=True, exist_ok=True)
    REFS_FILE.write_text(json.dumps(refs, indent=2) + "\n", encoding="utf-8")


async def tool_look(
    op: str,
    scene: str = "",
    target: str = "",
    cam: str = "",
    shade: str = "clay",
    overlays: bool = True,
    ref_path: str = "",
    diff_mode: str = "side_by_side",
    clip: str = "",
    frames: int = 6,
    frame: int = 1,
    crop: str = "",
) -> tuple[str, bytes | None]:
    if op == "view":
        try:
            p = safe_path(scene or target or ref_path, allow_missing=False)
            crop_box = None
            if crop:
                vals = [int(x.strip()) for x in crop.split(",")]
                if len(vals) == 4:
                    crop_box = (vals[0], vals[1], vals[2], vals[3])
            jpg = compress_preview_jpeg(p, max_side=1024, quality=72, crop=crop_box)
            return compact_json({"ok": True, "op": "view", "path": rel_str(p), "bytes": len(jpg)}), jpg
        except Exception as exc:
            return err_json("view_err", str(exc)), None

    if op == "lock":
        try:
            src = safe_path(ref_path or target, allow_missing=False)
            refs_dir = WORKSPACE_DIR / "refs"
            refs_dir.mkdir(parents=True, exist_ok=True)
            raw = src.read_bytes()
            h = hashlib.sha256(raw).hexdigest()[:12]
            dst = refs_dir / f"{cam or 'main'}_{h}{src.suffix.lower()}"
            if not dst.exists():
                dst.write_bytes(raw)
            with PILImage.open(dst) as im:
                aspect = round(im.size[0] / max(1, im.size[1]), 4)
            refs = _load_refs()
            refs[cam or "main"] = {"path": rel_str(dst), "hash": h, "aspect": aspect}
            _save_refs(refs)
            schedule_autosave()
            return compact_json({"ok": True, "locked": cam or "main", **refs[cam or "main"]}), None
        except Exception as exc:
            return err_json("lock_err", str(exc)), None

    if err := _require_blender():
        return err, None
    try:
        sc_rel = rel_str(safe_path(scene, allow_missing=False))
    except Exception as exc:
        return err_json("bad_path", str(exc)), None

    resolved_ref = ""
    if op == "diff":
        if ref_path:
            resolved_ref = rel_str(safe_path(ref_path, allow_missing=False))
        else:
            entry = _load_refs().get(cam or "main")
            if not entry:
                return err_json("no_ref", f"no locked ref for cam '{cam or 'main'}'", "call look(op='lock', cam=..., ref_path=...)"), None
            resolved_ref = entry["path"]

    payload = {
        "op": f"look_{op}", "scene": sc_rel, "target": target, "cam": cam, "shade": shade,
        "overlays": overlays, "ref_path": resolved_ref, "diff_mode": diff_mode,
        "clip": clip, "frames": max(2, min(frames, 12)), "frame": frame,
    }
    rec = JOBS.submit("look", _async_look, payload, uses_blender=True)
    deadline = time.monotonic() + LOOK_SYNC_WAIT_S
    while rec.state in ("queued", "running") and time.monotonic() < deadline:
        await asyncio.sleep(0.4)
    if rec.state in ("queued", "running"):
        return compact_json({
            "ok": True, "job_id": rec.id, "state": rec.state,
            "note": "still running; poll job(op='result', job_id=...), then look(op='view', scene=<result.view>)",
        }), None
    res = dict(rec.result or {})
    if rec.state != "done" or not res.get("ok"):
        return compact_json(res or {"ok": False, "err": rec.state, "msg": rec.error or rec.note}), None
    view = res.pop("view", "")
    jpg_bytes = (WORKSPACE_DIR / view).read_bytes() if view and (WORKSPACE_DIR / view).exists() else None
    return compact_json(res), jpg_bytes


async def _async_look(params: dict[str, Any], progress: Any) -> dict[str, Any]:
    progress(0.1, "running look")
    res = await asyncio.to_thread(_run_blender_sync, params, 600, None)
    if not res.get("ok"):
        return res
    img_out = res.pop("preview_path", "")
    if img_out and Path(img_out).exists():
        out_dir = CACHE_DIR / "previews"
        out_dir.mkdir(parents=True, exist_ok=True)
        dst = out_dir / f"look_{int(time.time() * 1000)}.jpg"
        dst.write_bytes(compress_preview_jpeg(Path(img_out), max_side=1024, quality=70))
        for old in sorted(out_dir.glob("look_*.jpg"))[:-20]:
            old.unlink(missing_ok=True)
        res["view"] = rel_str(dst)
    return res


async def _async_render(params: dict[str, Any], progress: Any) -> dict[str, Any]:
    progress(0.05, "starting cycles render")
    res = await asyncio.to_thread(_run_blender_sync, {"op": "render", **params}, BLENDER_TIMEOUT_S, progress)
    if res.get("ok"):
        schedule_autosave()
    return res


async def _async_remote_render(params: dict[str, Any], progress: Any) -> dict[str, Any]:
    res = await asyncio.to_thread(run_remote_render, params, progress)
    if res.get("ok"):
        schedule_autosave()
    return res


async def tool_render(
    scene: str,
    cam: str = "all",
    preset: str = "plate_mobile",
    samples: int = 48,
    look: str = "clean_studio",
    safe_zone: bool = False,
    passes: str = "",
    clip: str = "",
    frame_range: str = "",
    every: int = 1,
    fps: int = 12,
    package: str = "atlas",
    transparent: bool = False,
    remote: bool | None = None,
) -> str:
    use_remote = remote if remote is not None else (LOWCPU and remote_ready())
    if not use_remote:
        if err := _require_blender():
            return err
    try:
        sc_rel = rel_str(safe_path(scene, allow_missing=False))
    except Exception as exc:
        return err_json("bad_path", str(exc))
    params = {
        "scene": sc_rel, "cam": cam, "preset": preset, "samples": max(1, min(samples, 256)),
        "look": look, "safe_zone": safe_zone, "passes": [x.strip() for x in passes.split(",") if x.strip()],
        "clip": clip, "frame_range": frame_range, "every": max(1, every), "fps": max(1, min(fps, 60)),
        "package": package, "transparent": transparent, "ffmpeg": FFMPEG_BIN,
    }
    if use_remote:
        rec = JOBS.submit("render", _async_remote_render, params, uses_blender=False)
        extra = {"why": "host CPU is tiny, so rendering on GitHub Actions"} if remote is None else {}
        return compact_json({"ok": True, "job_id": rec.id, "state": rec.state, "where": "github-actions", **extra})
    rec = JOBS.submit("render", _async_render, params, uses_blender=True)
    extra = {"note": "slow host: set up remote render (guides/troubleshooting.md)"} if LOWCPU else {}
    return compact_json({"ok": True, "job_id": rec.id, "state": rec.state, "qpos": JOBS.queue_pos(rec.id), **extra})
