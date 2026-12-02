"""Asset tools (Poly Haven, gltf-transform, budget, gen3d), job control, guides, and temporary extensions."""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from .config import (
    CACHE_DIR,
    DEFAULT_MAX_CHARS,
    EXT_CACHE_DIR,
    GLTF_TRANSFORM_BIN,
    GUIDES_DIR,
    HEALTH,
    HF_TOKEN,
    TOKTX_BIN,
    WORKSPACE_DIR,
    load_budgets,
    redact,
    scrubbed_env,
)
from .git_ops import schedule_autosave
from .jobs import JOBS
from .utils import cap_text, compact_json, err_json, format_last_traceback, rel_str, safe_path

POLYHAVEN_UA = "PERIGEE-Studio-MCP/2.1 (https://github.com/perigee-studio)"


def _glb_quick_stats(glb_path: Path) -> dict[str, Any]:
    """Parse GLB binary header + JSON chunk without external dependencies."""
    raw = glb_path.read_bytes()
    if len(raw) < 20 or raw[:4] != b"glTF":
        raise ValueError("not a valid binary GLB file")
    chunk_len, chunk_type = struct.unpack_from("<II", raw, 12)
    if chunk_type != 0x4E4F534A:
        raise ValueError("missing JSON chunk in GLB")
    doc = json.loads(raw[20 : 20 + chunk_len].decode("utf-8"))
    accessors = doc.get("accessors", [])
    tris = 0
    draws = 0
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            draws += 1
            if "indices" in prim:
                tris += accessors[prim["indices"]].get("count", 0) // 3
            elif "POSITION" in prim.get("attributes", {}):
                tris += accessors[prim["attributes"]["POSITION"]].get("count", 0) // 3
    return {
        "bytes": len(raw),
        "tris": tris,
        "draws": draws,
        "materials": len(doc.get("materials", [])),
        "images": len(doc.get("images", [])),
    }


def check_glb_budget(glb_rel: str, asset_type: str = "prop") -> dict[str, Any]:
    p = safe_path(glb_rel, allow_missing=False)
    stats = _glb_quick_stats(p)
    budgets = load_budgets().get("assets", {})
    asset_type = asset_type if asset_type in budgets else "prop"
    lim = budgets.get(asset_type, {"max_tris": 4000, "max_draws": 3})
    issues: list[str] = []
    if stats["tris"] > lim.get("max_tris", 999999):
        issues.append(f"tris {stats['tris']}>{lim['max_tris']}")
    if stats["draws"] > lim.get("max_draws", 999):
        issues.append(f"draws {stats['draws']}>{lim['max_draws']}")
    return {"ok": True, "file": glb_rel, "type": asset_type, "pass": len(issues) == 0, "issues": issues, **stats}


async def _polyhaven_search(query: str, asset_type: str = "textures") -> str:
    t = asset_type if asset_type in ("textures", "hdris", "models") else "textures"
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": POLYHAVEN_UA}) as client:
        r = await client.get(f"https://api.polyhaven.com/assets?t={t}")
        r.raise_for_status()
        data = r.json()
    q = query.lower().strip()
    matches: list[dict[str, Any]] = []
    for aid, info in data.items():
        hay = f"{aid} {info.get('name','')} {' '.join(info.get('tags',[]))} {' '.join(info.get('categories',[]))}".lower()
        if not q or all(tok in hay for tok in q.split()):
            matches.append({"id": aid, "cat": info.get("categories", [])[:2], "tags": info.get("tags", [])[:4]})
            if len(matches) >= 20:
                break
    return compact_json({"ok": True, "type": t, "count": len(matches), "items": matches})


async def _polyhaven_get(asset_id: str, res: str = "1k") -> str:
    dest = CACHE_DIR / "polyhaven" / asset_id
    dest.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(timeout=60, follow_redirects=True, headers={"User-Agent": POLYHAVEN_UA}) as client:
        r = await client.get(f"https://api.polyhaven.com/files/{asset_id}")
        r.raise_for_status()
        files = r.json()
        downloaded: list[str] = []
        # HDRI
        if "hdri" in files and res in files["hdri"]:
            fmt = "exr" if "exr" in files["hdri"][res] else next(iter(files["hdri"][res]))
            url = files["hdri"][res][fmt]["url"]
            out = dest / f"{asset_id}_{res}.{fmt}"
            if not out.exists():
                resp = await client.get(url)
                resp.raise_for_status()
                out.write_bytes(resp.content)
            downloaded.append(rel_str(out))
        else:
            # PBR texture maps
            for mkey in ("Diffuse", "Rough", "nor_gl", "arm", "Metal"):
                if mkey in files and res in files[mkey]:
                    fmt = "jpg" if "jpg" in files[mkey][res] else next(iter(files[mkey][res]))
                    url = files[mkey][res][fmt]["url"]
                    out = dest / f"{asset_id}_{mkey}_{res}.{fmt}"
                    if not out.exists():
                        resp = await client.get(url)
                        resp.raise_for_status()
                        out.write_bytes(resp.content)
                    downloaded.append(rel_str(out))
    # Record CC0 credit in ASSETS.md
    credits_file = WORKSPACE_DIR / "ASSETS.md"
    line = f"- `{asset_id}` ({res}) — Poly Haven (CC0)\n"
    if credits_file.exists():
        txt = credits_file.read_text(encoding="utf-8")
        if f"`{asset_id}`" not in txt:
            credits_file.write_text(txt + line, encoding="utf-8")
    else:
        credits_file.write_text("# Third-Party Assets\n\n" + line, encoding="utf-8")
    schedule_autosave()
    return compact_json({"ok": True, "id": asset_id, "res": res, "files": downloaded})


async def _async_gen3d(params: dict[str, Any], progress: Any) -> dict[str, Any]:
    from gradio_client import Client, handle_file

    img_p = safe_path(params["src"], allow_missing=False)
    spaces_file = WORKSPACE_DIR / "spaces.json"
    spaces = json.loads(spaces_file.read_text(encoding="utf-8")) if spaces_file.exists() else []
    if not spaces:
        return {"ok": False, "err": "no_spaces", "msg": "spaces.json has no configured Spaces"}
    out_dir = WORKSPACE_DIR / "assets" / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []
    for idx, sp in enumerate(spaces):
        sid = sp["space"]
        progress(0.1 + 0.7 * (idx / max(1, len(spaces))), f"trying {sid}")
        try:
            client = await asyncio.to_thread(Client, sid, hf_token=HF_TOKEN or None)
            api_name = sp.get("api_name", "/predict")
            res = await asyncio.to_thread(client.predict, handle_file(str(img_p)), api_name=api_name)
            # Extract first file path returned by Gradio
            cand = res[0] if isinstance(res, (list, tuple)) else res
            if isinstance(cand, dict) and "value" in cand:
                cand = cand["value"]
            src_glb = Path(str(cand))
            if not src_glb.exists():
                raise FileNotFoundError(f"Space returned missing path: {cand}")
            dst = out_dir / f"{img_p.stem}_{sid.split('/')[-1].lower()}{src_glb.suffix or '.glb'}"
            shutil.copy2(src_glb, dst)
            budget = check_glb_budget(rel_str(dst), "prop") if dst.suffix.lower() == ".glb" else {}
            schedule_autosave()
            return {"ok": True, "space": sid, "path": rel_str(dst), "budget": budget}
        except Exception as exc:
            errors.append(f"{sid}: {str(exc)[:80]}")
    return {"ok": False, "err": "gen3d_failed", "msg": "; ".join(errors)[:280], "fix": "edit spaces.json or retry later"}


async def tool_assets(op: str, query: str = "", asset_type: str = "textures", asset_id: str = "", res: str = "1k", src: str = "", dst: str = "", tex_format: str = "webp") -> str:
    try:
        if op == "search":
            return await _polyhaven_search(query, asset_type)
        if op == "get":
            if not asset_id:
                return err_json("bad_args", "asset_id required")
            return await _polyhaven_get(asset_id, res)
        if op == "budget":
            return compact_json(check_glb_budget(src, asset_type or "prop"))
        if op == "optimize":
            st = HEALTH.components.get("gltf_transform")
            if not st or not st.ok:
                return err_json("missing_tool", "gltf-transform not available")
            inp = safe_path(src, allow_missing=False)
            outp = safe_path(dst or rel_str(inp).replace(".glb", "_opt.glb"))
            outp.parent.mkdir(parents=True, exist_ok=True)
            fmt = "ktx2" if (tex_format == "ktx2" and HEALTH.components.get("toktx") and HEALTH.components["toktx"].ok) else "webp"
            cmd = [GLTF_TRANSFORM_BIN, "optimize", str(inp), str(outp), "--compress", "meshopt", "--texture-compress", fmt, "--texture-size", "1024"]
            r = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, timeout=180, env=scrubbed_env())
            if r.returncode != 0:
                return err_json("optimize_err", r.stderr or r.stdout)
            schedule_autosave()
            return compact_json({"ok": True, "out": rel_str(outp), "budget": check_glb_budget(rel_str(outp), asset_type or "prop")})
        if op == "gen3d":
            safe_path(src, allow_missing=False)
            rec = JOBS.submit("gen3d", _async_gen3d, {"src": src}, uses_blender=False)
            return compact_json({"ok": True, "job_id": rec.id, "state": rec.state})
        if op == "list":
            items: list[str] = []
            for base in (WORKSPACE_DIR / "assets", WORKSPACE_DIR / "plates", CACHE_DIR / "polyhaven"):
                if base.exists():
                    for p in sorted(base.rglob("*")):
                        if p.is_file():
                            items.append(f"{rel_str(p)} {p.stat().st_size}B")
            return compact_json({"ok": True, "count": len(items), "items": items[:100]})
        return err_json("bad_op", f"unknown assets op: {op}", "use search|get|optimize|budget|gen3d|list")
    except Exception as exc:
        return err_json("assets_err", str(exc))


def tool_job(op: str = "list", job_id: str = "") -> str:
    if op == "list":
        return compact_json({"ok": True, "jobs": JOBS.list_recent(15)})
    rec = JOBS.get(job_id)
    if not rec:
        import re as _re
        if _re.fullmatch(r"[a-z]{4}_[0-9a-f]{8}", job_id or ""):
            return compact_json({"ok": False, "state": "lost", "err": "unknown id: the server restarted (job records do not survive restarts) or the id is mistyped", "fix": "re-run the job"})
        return err_json("not_found", f"unknown job_id: {job_id}")
    if op == "status":
        return compact_json({"ok": True, **rec.summary(JOBS.queue_pos(job_id))})
    if op == "result":
        if rec.state != "done":
            return compact_json({"ok": False, "state": rec.state, "err": rec.error or "not finished yet"})
        return compact_json({"ok": True, "id": rec.id, "result": rec.result})
    if op == "cancel":
        ok = JOBS.cancel(job_id)
        return compact_json({"ok": ok, "id": job_id, "state": rec.state})
    return err_json("bad_op", f"unknown job op: {op}", "use list|status|result|cancel")


def _auto_kit_guide() -> str:
    """Auto-generate signature index from workspace/kit docstrings so it never goes stale."""
    kit_dir = WORKSPACE_DIR / "kit"
    lines = ["# kit API Reference (auto-generated)\n"]
    if not kit_dir.exists():
        return "kit/ not found in workspace"
    for py in sorted(kit_dir.glob("*.py")):
        if py.name == "__init__.py":
            continue
        lines.append(f"## {py.name}")
        for ln in py.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = ln.strip()
            if s.startswith("def ") and not s.startswith("def _"):
                lines.append(f"- `{s.rstrip(':')}`")
    return "\n".join(lines)


def list_guide_topics() -> dict[str, str]:
    topics: dict[str, str] = {"kit": "Auto-generated signature index of kit/ helpers"}
    if GUIDES_DIR.exists():
        for p in sorted(GUIDES_DIR.glob("*.md")):
            first = next((ln.lstrip("# ").strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()), p.stem)
            topics[p.stem] = first[:80]
    return topics


def tool_guide(topic: str = "", max_chars: int = DEFAULT_MAX_CHARS) -> str:
    topics = list_guide_topics()
    if not topic:
        return "\n".join(f"{k}: {v}" for k, v in topics.items())
    if topic == "kit":
        return cap_text(_auto_kit_guide(), max_chars)
    p = GUIDES_DIR / f"{topic}.md"
    if not p.exists():
        return err_json("not_found", f"unknown guide '{topic}'", f"valid: {', '.join(topics)}")
    return cap_text(p.read_text(encoding="utf-8"), max_chars)


def _ext_paths(name: str) -> tuple[Path, Path]:
    safe_name = "".join(c for c in name if c.isalnum() or c in ("_", "-"))
    if not safe_name:
        raise ValueError("invalid extension name")
    return EXT_CACHE_DIR / f"{safe_name}.py", EXT_CACHE_DIR / f"{safe_name}.meta.json"


def _prune_expired_exts() -> None:
    if not EXT_CACHE_DIR.exists():
        return
    now = time.time()
    for meta in EXT_CACHE_DIR.glob("*.meta.json"):
        try:
            d = json.loads(meta.read_text(encoding="utf-8"))
            if d.get("expires_at", 0) <= now:
                meta.unlink(missing_ok=True)
                (EXT_CACHE_DIR / f"{d['name']}.py").unlink(missing_ok=True)
        except Exception:
            pass


def tool_ext(op: str, name: str = "", code: str = "", args: dict[str, Any] | None = None, ttl_hours: float = 24.0) -> str:
    EXT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _prune_expired_exts()
    try:
        if op == "list":
            temp = [p.stem for p in sorted(EXT_CACHE_DIR.glob("*.py"))]
            perm_dir = WORKSPACE_DIR / "ext"
            perm = [p.stem for p in sorted(perm_dir.glob("*.py"))] if perm_dir.exists() else []
            return compact_json({"ok": True, "temp": temp, "permanent": perm})
        if op == "add":
            py, meta = _ext_paths(name)
            compile(code, f"ext/{name}.py", "exec")
            py.write_text(code, encoding="utf-8")
            meta.write_text(json.dumps({"name": py.stem, "expires_at": time.time() + max(0.1, ttl_hours) * 3600}), encoding="utf-8")
            return compact_json({"ok": True, "added": py.stem, "ttl_h": ttl_hours})
        if op == "rm":
            py, meta = _ext_paths(name)
            py.unlink(missing_ok=True)
            meta.unlink(missing_ok=True)
            return compact_json({"ok": True, "rm": py.stem})
        if op == "promote":
            py, meta = _ext_paths(name)
            if not py.exists():
                return err_json("not_found", f"temp extension '{name}' not found")
            dst = WORKSPACE_DIR / "ext" / py.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(py, dst)
            schedule_autosave()
            return compact_json({"ok": True, "promoted": rel_str(dst)})
        if op == "run":
            py, _ = _ext_paths(name)
            perm = WORKSPACE_DIR / "ext" / f"{py.stem}.py"
            target = py if py.exists() else (perm if perm.exists() else None)
            if not target:
                return err_json("not_found", f"extension '{name}' not found")
            harness = (
                "import importlib.util, json, sys; "
                "spec = importlib.util.spec_from_file_location('ext_mod', sys.argv[1]); "
                "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
                "res = mod.run(json.loads(sys.argv[2]), sys.argv[3]); "
                "print(json.dumps({'ok': True, 'result': res}, default=str))"
            )
            extlib = str(Path(__file__).resolve().parent / "extlib")
            ext_env = scrubbed_env({
                "PYTHONPATH": extlib,
                "STUDIO_WS": str(WORKSPACE_DIR),
                "BLENDER_BIN": str(os.environ.get("BLENDER_BIN", "blender")),
                "FFMPEG_BIN": str(os.environ.get("FFMPEG_BIN", "ffmpeg")),
            })
            r = subprocess.run(
                [sys.executable, "-c", harness, str(target), json.dumps(args or {}), str(WORKSPACE_DIR)],
                cwd=str(WORKSPACE_DIR),
                capture_output=True,
                text=True,
                timeout=60,
                env=ext_env,
            )
            if r.returncode != 0:
                return err_json("ext_err", format_last_traceback(r.stderr or r.stdout))
            return cap_text(r.stdout.strip(), DEFAULT_MAX_CHARS)
        return err_json("bad_op", f"unknown ext op: {op}", "use add|run|list|rm|promote")
    except Exception as exc:
        return err_json("ext_err", str(exc))
