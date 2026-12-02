"""Main Starlette + FastMCP (stateless Streamable HTTP) ASGI app with schema slimming, background boot, and RedactFilter."""
from __future__ import annotations

import contextlib
import logging
import os
import threading
from typing import Any, AsyncIterator

import uvicorn
from mcp.server.fastmcp import FastMCP, Image
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.routing import Route

from .auth import PathTokenMiddleware
from .config import DEFAULT_MAX_CHARS, MCP_TOKEN, redact, run_self_checks
from .git_ops import cold_start_workspace
from .jobs import JOBS
from .tools_assets import tool_assets, tool_ext, tool_guide, tool_job
def _harden_process() -> None:
    """Make this process non-dumpable so same-user subprocesses (extensions) cannot read its environment or memory via /proc."""
    try:
        import ctypes

        ctypes.CDLL(None, use_errno=True).prctl(4, 0, 0, 0, 0)  # PR_SET_DUMPABLE = 4
    except Exception:
        pass


_harden_process()
from .tools_repo import tool_edit, tool_files, tool_find, tool_git, tool_map, tool_orient, tool_pin, tool_read
from .tools_studio import quick_lint_hook, tool_lint, tool_look, tool_render
from .utils import compact_json, make_test_png_bytes
from .web_routes import (
    api_download,
    api_git_action,
    api_state,
    api_thumb,
    api_upload,
    auth_health,
    public_download_link,
    public_health,
    web_index,
)


class RedactFilter(logging.Filter):
    """Guarantees secrets are never written to any Python or library log."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if record.args:
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        return True


def strip_schema_bloat(obj: Any) -> Any:
    """Slim JSON Schemas: drop redundant 'title', null defaults, and anyOf-null wrappers to save tokens per turn."""
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        if "anyOf" in obj and isinstance(obj["anyOf"], list):
            non_null = [x for x in obj["anyOf"] if not (isinstance(x, dict) and x.get("type") == "null")]
            if len(non_null) == 1 and isinstance(non_null[0], dict):
                merged = dict(obj)
                merged.pop("anyOf", None)
                merged.update(non_null[0])
                return strip_schema_bloat(merged)
        for k, v in obj.items():
            if k == "title":
                continue
            if k == "default" and v is None:
                continue
            out[k] = strip_schema_bloat(v)
        return out
    if isinstance(obj, list):
        return [strip_schema_bloat(x) for x in obj]
    return obj


mcp = FastMCP(
    "perigee-studio",
    stateless_http=True,
    json_response=True,
    streamable_http_path="/mcp",
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


@mcp.tool(description="Session start: CLAUDE.md, next PLAN.md stage, branch, pins, jobs, health; check=true adds self-test image. Pass known=<claude_md_sha> from an earlier call to skip resending an unchanged CLAUDE.md.")
def orient(check: bool = False, known: str = "") -> Any:
    data = tool_orient(check=check, known=known)
    txt = compact_json(data)
    if check:
        return [txt, Image(data=make_test_png_bytes(), format="png")]
    return txt


@mcp.tool(description="Compact repo map with sizes and line counts; collapses large directories.")
def map(path: str = ".", depth: int = 3, glob: str = "", ignore: str = "", max_chars: int = DEFAULT_MAX_CHARS) -> str:
    return tool_map(path=path, depth=depth, glob=glob, ignore=ignore, max_chars=max_chars)


@mcp.tool(description="Read one or many files or pin aliases with optional line range; returns metadata for binaries.")
def read(paths: list[str] | str, line_range: str = "", max_chars: int = DEFAULT_MAX_CHARS) -> str:
    return tool_read(paths=paths, line_range=line_range, max_chars=max_chars)


@mcp.tool(description="Ripgrep regex/text search across workspace returning path:line: text matches.")
def find(query: str, path: str = ".", glob: str = "", context: int = 0, limit: int = 50, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    return tool_find(query=query, path=path, glob=glob, context=context, limit=limit, max_chars=max_chars)


@mcp.tool(description="Batch text edits (write, patch, insert, delete_lines) with automatic post-edit syntax and quick lint hook.")
def edit(ops: list[dict[str, Any]]) -> str:
    return tool_edit(ops=ops, quick_lint_fn=quick_lint_hook)


@mcp.tool(description="File ops: mv, cp, rm, mkdir, zip, unzip, fetch (URL to workspace), link (expiring download).")
def files(op: str, src: str = "", dst: str = "", url: str = "", overwrite: bool = True) -> str:
    return tool_files(op=op, src=src, dst=dst, url=url, overwrite=overwrite)


@mcp.tool(description="Manage short path aliases (list, set, rm) stored in .studio/pins.json without moving files.")
def pin(op: str = "list", alias: str = "", path: str = "") -> str:
    return tool_pin(op=op, alias=alias, path=path)


@mcp.tool(description="Git ops: status, diff, branch, switch, commit, push, snapshot, log, rollback, merge, delete_branch.")
def git(op: str, name: str = "", msg: str = "", ref: str = "", hunks: bool = False, force: bool = False, confirm: bool = False, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    return tool_git(op=op, name=name, msg=msg, ref=ref, hunks=hunks, force=force, confirm=confirm, max_chars=max_chars)


@mcp.tool(description="Compile Blender scene script and return zero-vision-token spatial lint, mesh hygiene, and budget report.")
async def lint(scene: str, asset_type: str = "prop", export_glb: str = "", async_job: bool = False) -> str:
    return await tool_lint(scene=scene, asset_type=asset_type, export_glb=export_glb, async_job=async_job)


@mcp.tool(description="Visual and motion inspection: sheet, zoom, diff, lock, cam, view, strip, motion.")
async def look(
    op: str, scene: str = "", target: str = "", cam: str = "", shade: str = "clay", overlays: bool = True,
    ref_path: str = "", diff_mode: str = "side_by_side", clip: str = "", frames: int = 6, frame: int = 1, crop: str = "",
) -> Any:
    summary, jpg = await tool_look(
        op=op, scene=scene, target=target, cam=cam, shade=shade, overlays=overlays,
        ref_path=ref_path, diff_mode=diff_mode, clip=clip, frames=frames, frame=frame, crop=crop,
    )
    return [summary, Image(data=jpg, format="jpeg")] if jpg is not None else summary


@mcp.tool(description="Async Cycles CPU render for final 2D plates, passes, or animated clips and sprite sheets. remote=true/false forces GitHub Actions or local; default auto uses Actions when the host CPU is tiny.")
async def render(
    scene: str, cam: str = "all", preset: str = "plate_mobile", samples: int = 48, look: str = "clean_studio",
    safe_zone: bool = False, passes: str = "", clip: str = "", frame_range: str = "", every: int = 1,
    fps: int = 12, package: str = "atlas", transparent: bool = False, remote: bool | None = None,
) -> str:
    return await tool_render(
        scene=scene, cam=cam, preset=preset, samples=samples, look=look, safe_zone=safe_zone,
        passes=passes, clip=clip, frame_range=frame_range, every=every, fps=fps, package=package,
        transparent=transparent, remote=remote,
    )


@mcp.tool(description="Assets ops: search/get (Poly Haven), optimize (gltf-transform), budget, gen3d (2D-to-3D Spaces), list.")
async def assets(op: str, query: str = "", asset_type: str = "textures", asset_id: str = "", res: str = "1k", src: str = "", dst: str = "", tex_format: str = "webp") -> str:
    return await tool_assets(op=op, query=query, asset_type=asset_type, asset_id=asset_id, res=res, src=src, dst=dst, tex_format=tex_format)


@mcp.tool(description="Async job control: list, status, result, cancel.")
def job(op: str = "list", job_id: str = "") -> str:
    return tool_job(op=op, job_id=job_id)


@mcp.tool(description="Read an on-demand studio reference guide by topic, or list all topics when empty.")
def guide(topic: str = "", max_chars: int = DEFAULT_MAX_CHARS) -> str:
    return tool_guide(topic=topic, max_chars=max_chars)


@mcp.tool(description="Temporary sandboxed Python extensions with TTL: add, run, list, rm, promote.")
def ext(op: str, name: str = "", code: str = "", args: dict[str, Any] | None = None, ttl_hours: float = 24.0) -> str:
    return tool_ext(op=op, name=name, code=code, args=args, ttl_hours=ttl_hours)


@mcp.resource("guide://index")
def res_guide_index() -> str:
    return tool_guide("")


@mcp.resource("guide://{topic}")
def res_guide_topic(topic: str) -> str:
    return tool_guide(topic)


# Slim all registered FastMCP tool schemas at startup
if hasattr(mcp, "_tool_manager") and hasattr(mcp._tool_manager, "_tools"):
    for _t in mcp._tool_manager._tools.values():
        if hasattr(_t, "parameters") and isinstance(_t.parameters, dict):
            _t.parameters = strip_schema_bloat(_t.parameters)


def _boot_background() -> None:
    cold_start_workspace()
    run_self_checks()
    JOBS.recover_on_boot()


mcp_asgi_app = mcp.streamable_http_app()


@contextlib.asynccontextmanager
async def lifespan(_app: Starlette) -> AsyncIterator[None]:
    threading.Thread(target=_boot_background, daemon=True, name="studio-boot").start()
    async with mcp.session_manager.run():
        yield


inner_app = Starlette(
    routes=[
        Route("/health", public_health, methods=["GET"]),
        Route("/_auth_health", auth_health, methods=["GET"]),
        Route("/dl/{token:str}", public_download_link, methods=["GET"]),
        Route("/", web_index, methods=["GET"]),
        Route("/api/state", api_state, methods=["GET"]),
        Route("/api/upload", api_upload, methods=["POST"]),
        Route("/api/download", api_download, methods=["GET"]),
        Route("/api/thumb", api_thumb, methods=["GET"]),
        Route("/api/git", api_git_action, methods=["POST"]),
        *list(mcp_asgi_app.routes),
    ],
    lifespan=lifespan,
)

app = PathTokenMiddleware(inner_app, token=MCP_TOKEN)


def _configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.addFilter(RedactFilter())
    logging.getLogger().handlers[:] = [handler]
    logging.getLogger().setLevel(logging.INFO)
    for noisy in ("uvicorn.access", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


if __name__ == "__main__":
    _configure_logging()
    port = int(os.environ.get("PORT", "7860"))
    uvicorn.run(app, host="0.0.0.0", port=port, access_log=False, proxy_headers=True, forwarded_allow_ips="*")
