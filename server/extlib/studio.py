"""Helper module available to temporary `ext` scripts via `import studio` (scrubbed env, no secrets)."""
from __future__ import annotations

import glob
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

WS = Path(os.environ.get("STUDIO_WS", ".")).resolve()
BLENDER = os.environ.get("BLENDER_BIN", "blender")
FFMPEG = os.environ.get("FFMPEG_BIN", "ffmpeg")


def path(rel: str) -> Path:
    """Resolve a workspace-relative path; rejects escapes."""
    full = (WS / rel).resolve()
    if full != WS and WS not in full.parents:
        raise ValueError(f"path escapes workspace: {rel}")
    return full


def image(rel: str) -> Any:
    """Open an image from the workspace with Pillow."""
    from PIL import Image
    return Image.open(path(rel))


def latest_blend(scene: str) -> str | None:
    """Return path of newest cached .blend for a scene (built by lint/look/render), or None."""
    stem = Path(scene).stem
    hits = sorted(glob.glob(str(WS / ".cache" / "blends" / f"{stem}_*.blend")), key=os.path.getmtime)
    return hits[-1] if hits else None


def blender(code: str, scene: str | None = None, args: dict[str, Any] | None = None, timeout: int = 300) -> Any:
    """Run Python inside headless Blender with `kit` importable. Set RESULT (JSON-able) in code."""
    td = Path(tempfile.mkdtemp(prefix="extbl-"))
    out = td / "out.json"
    blend = latest_blend(scene) if scene else None
    if scene and not blend:
        raise RuntimeError(f"no cached .blend for '{scene}'; run lint(scene=...) first")
    script = td / "s.py"
    script.write_text(
        "import sys, json, bpy\n"
        f"sys.path.insert(0, {str(WS)!r})\n"
        + (f"bpy.ops.wm.open_mainfile(filepath={blend!r})\n" if blend else "")
        + f"ARGS = json.loads({json.dumps(json.dumps(args or {}))})\nRESULT = None\n"
        + code
        + f"\nopen({str(out)!r}, 'w').write(json.dumps(RESULT, default=str))\n",
        encoding="utf-8",
    )
    r = subprocess.run(
        [BLENDER, "-b", "--factory-startup", "-noaudio", "-t", "2", "--python-exit-code", "3", "--python", str(script)],
        cwd=str(WS),
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    if not out.exists():
        tail = [ln for ln in (r.stdout + "\n" + r.stderr).splitlines() if ln.strip()][-3:]
        raise RuntimeError(" | ".join(tail) or f"blender exit {r.returncode}")
    return json.loads(out.read_text(encoding="utf-8"))


def ffmpeg(args: list[str], timeout: int = 120) -> str:
    """Run ffmpeg in workspace cwd."""
    r = subprocess.run([FFMPEG, *args], cwd=str(WS), capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout)[-300:])
    return "ok"
