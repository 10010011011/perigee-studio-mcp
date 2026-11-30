"""Phone web UI routes: streaming upload (+unzip), workspace browser, plate gallery, jobs, git, health."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response

from .config import CACHE_DIR, HEALTH, MAX_UPLOAD_BYTES, WEB_DIR, WORKSPACE_DIR
from .git_ops import current_branch, is_dirty, run_git, schedule_autosave
from .jobs import JOBS
from .tools_repo import DEFAULT_IGNORES, safe_unzip, tool_git
from .tools_studio import compress_preview_jpeg
from .utils import consume_download_link, rel_str, safe_path


async def public_health(_: Request) -> Response:
    return PlainTextResponse("ok")


async def auth_health(_: Request) -> Response:
    return JSONResponse(HEALTH.to_dict(JOBS.queue_length()))


async def web_index(_: Request) -> Response:
    idx = WEB_DIR / "index.html"
    if not idx.exists():
        return PlainTextResponse("web UI missing", status_code=500)
    return HTMLResponse(idx.read_text(encoding="utf-8"))


async def api_state(_: Request) -> Response:
    plates_dir = WORKSPACE_DIR / "plates"
    plates: list[dict[str, Any]] = []
    if plates_dir.exists():
        for p in sorted(plates_dir.rglob("*"), key=lambda x: x.stat().st_mtime, reverse=True):
            if p.is_file() and p.suffix.lower() in (".webp", ".png", ".jpg", ".jpeg"):
                plates.append({"path": rel_str(p), "bytes": p.stat().st_size})
    files: list[dict[str, Any]] = []
    for p in sorted(WORKSPACE_DIR.rglob("*")):
        if p.is_file() and not any(part in DEFAULT_IGNORES for part in p.parts):
            files.append({"path": rel_str(p), "bytes": p.stat().st_size})
            if len(files) >= 300:
                break
    return JSONResponse({
        "health": HEALTH.to_dict(JOBS.queue_length()),
        "git": {"branch": current_branch(), "dirty": is_dirty(), "autosave": HEALTH.last_autosave or "never"},
        "jobs": JOBS.list_recent(15),
        "plates": plates[:100],
        "files": files,
    })


async def api_upload(request: Request) -> Response:
    form = await request.form()
    dest_raw = str(form.get("dest", "uploads")).strip() or "uploads"
    unzip_flag = str(form.get("unzip", "false")).lower() in ("1", "true", "yes", "on")
    try:
        dest_dir = safe_path(dest_raw)
        dest_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        return JSONResponse({"ok": False, "err": str(exc)}, status_code=400)

    saved: list[dict[str, Any]] = []
    for item in form.getlist("files"):
        if not hasattr(item, "filename") or not item.filename:
            continue
        fname = Path(item.filename).name
        target = safe_path(f"{rel_str(dest_dir)}/{fname}")
        total = 0
        with open(target, "wb") as f:
            while True:
                chunk = await item.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    f.close()
                    target.unlink(missing_ok=True)
                    return JSONResponse({"ok": False, "err": f"{fname} exceeds upload cap"}, status_code=413)
                f.write(chunk)
        entry: dict[str, Any] = {"file": rel_str(target), "bytes": total}
        if unzip_flag and target.suffix.lower() == ".zip":
            entry["unzip"] = await asyncio.to_thread(safe_unzip, target, dest_dir, True)
        saved.append(entry)
    if saved:
        schedule_autosave()
    return JSONResponse({"ok": True, "saved": saved})


async def api_download(request: Request) -> Response:
    rel = request.query_params.get("path", "")
    try:
        p = safe_path(rel, allow_missing=False)
        if p.is_dir():
            return JSONResponse({"ok": False, "err": "cannot download directory"}, status_code=400)
        return FileResponse(p, filename=p.name)
    except Exception as exc:
        return JSONResponse({"ok": False, "err": str(exc)}, status_code=404)


async def api_thumb(request: Request) -> Response:
    rel = request.query_params.get("path", "")
    try:
        p = safe_path(rel, allow_missing=False)
        tdir = CACHE_DIR / "thumbs"
        tdir.mkdir(parents=True, exist_ok=True)
        tfile = tdir / f"{rel.replace('/', '_')}.jpg"
        if not tfile.exists() or tfile.stat().st_mtime < p.stat().st_mtime:
            jpg = await asyncio.to_thread(compress_preview_jpeg, p, 360, 72)
            tfile.write_bytes(jpg)
        return FileResponse(tfile, media_type="image/jpeg")
    except Exception as exc:
        return JSONResponse({"ok": False, "err": str(exc)}, status_code=404)


async def api_git_action(request: Request) -> Response:
    body = await request.json()
    op = str(body.get("op", "snapshot"))
    msg = str(body.get("msg", ""))
    res = await asyncio.to_thread(tool_git, op, msg=msg)
    return Response(res, media_type="application/json")


async def public_download_link(request: Request) -> Response:
    tok = request.path_params.get("token", "")
    rel = consume_download_link(tok)
    if not rel:
        return PlainTextResponse("Not Found", status_code=404)
    try:
        p = safe_path(rel, allow_missing=False)
        return FileResponse(p, filename=p.name)
    except Exception:
        return PlainTextResponse("Not Found", status_code=404)
