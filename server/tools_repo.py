"""Mini-GitHub orientation, map, read, find, and edit tools with deterministic post-edit hooks."""
from __future__ import annotations

import ast
import fnmatch
import hashlib
import json
import os
import re
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Any

from .config import (
    DEFAULT_MAX_CHARS,
    EXT_CACHE_DIR,
    HEALTH,
    RG_BIN,
    WORKSPACE_DIR,
    run_self_checks,
    scrubbed_env,
)
from .git_ops import current_branch, is_dirty, schedule_autosave
from .jobs import JOBS
from .tools_files import DEFAULT_IGNORES, safe_unzip, tool_files, tool_git, tool_pin  # re-exported
from .utils import cap_text, compact_json, err_json, load_pins, rel_str, safe_path


def _next_plan_stage() -> str:
    plan = WORKSPACE_DIR / "PLAN.md"
    if not plan.exists():
        return ""
    lines = plan.read_text(encoding="utf-8", errors="replace").splitlines()
    for i, ln in enumerate(lines):
        if re.match(r"^\s*-\s*\[\s*\]", ln):
            block = [ln.strip()]
            for nxt in lines[i + 1 : i + 6]:
                if re.match(r"^\s*-\s*\[", nxt) or nxt.startswith("#"):
                    break
                if nxt.strip():
                    block.append(nxt.strip())
            return " | ".join(block)
    return "all stages complete"


def _count_live_exts() -> int:
    if not EXT_CACHE_DIR.exists():
        return 0
    now = time.time()
    n = 0
    for meta in EXT_CACHE_DIR.glob("*.meta.json"):
        try:
            d = json.loads(meta.read_text(encoding="utf-8"))
            if d.get("expires_at", 0) > now:
                n += 1
        except Exception:
            pass
    return n


def tool_orient(check: bool = False, known: str = "") -> dict[str, Any]:
    if check:
        run_self_checks()
    claude_md = WORKSPACE_DIR / "CLAUDE.md"
    claude_txt = claude_md.read_text(encoding="utf-8", errors="replace")[:4000] if claude_md.exists() else ""
    claude_sha = hashlib.sha256(claude_txt.encode("utf-8")).hexdigest()[:8]
    out: dict[str, Any] = {
        "ok": True,
        "branch": current_branch(),
        "dirty": is_dirty(),
        "autosave": HEALTH.last_autosave or "never",
        "health": HEALTH.one_line(),
        "pins": load_pins(),
        "next_plan": _next_plan_stage(),
        "jobs": [j for j in JOBS.list_recent(8) if j["state"] in ("queued", "running", "done")][:5],
        "live_exts": _count_live_exts(),
        "claude_md_sha": claude_sha,
        "claude_md": "unchanged" if known and known == claude_sha else claude_txt,
    }
    if HEALTH.autosave_restored:
        out["recovered"] = HEALTH.autosave_restore_msg
        HEALTH.autosave_restored = False
    if check:
        out["components"] = HEALTH.to_dict(JOBS.queue_length())["components"]
    return out


def tool_map(path: str = ".", depth: int = 3, glob: str = "", ignore: str = "", max_chars: int = DEFAULT_MAX_CHARS) -> str:
    try:
        root = safe_path(path, allow_missing=False)
    except Exception as exc:
        return err_json("bad_path", str(exc), "use a workspace-relative path")
    ign = set(DEFAULT_IGNORES) | {x.strip() for x in ignore.split(",") if x.strip()}
    rows: list[str] = []

    def _walk(cur: Path, d: int) -> None:
        if d > depth:
            return
        try:
            entries = sorted(cur.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        if len(entries) > 60:
            rows.append(f"{rel_str(cur)}/ [{len(entries)} items collapsed]")
            return
        for p in entries:
            if p.name in ign:
                continue
            r = rel_str(p)
            if p.is_dir():
                rows.append(f"{r}/")
                _walk(p, d + 1)
            else:
                if glob and not fnmatch.fnmatch(p.name, glob) and not fnmatch.fnmatch(r, glob):
                    continue
                sz = p.stat().st_size
                lines_s = ""
                if sz < 256 * 1024 and p.suffix.lower() in (".py", ".md", ".json", ".txt", ".js", ".ts", ".html", ".css", ".yml", ".yaml"):
                    try:
                        lines_s = f" {p.read_text(encoding='utf-8', errors='ignore').count(chr(10))+1}L"
                    except Exception:
                        pass
                rows.append(f"{r} {sz}B{lines_s}")

    if root.is_file():
        rows.append(f"{rel_str(root)} {root.stat().st_size}B")
    else:
        _walk(root, 1)
    return cap_text("\n".join(rows) or "(empty)", max_chars, "narrow path or depth")


def _binary_meta(p: Path) -> dict[str, Any]:
    meta: dict[str, Any] = {"path": rel_str(p), "bytes": p.stat().st_size, "bin": True}
    suf = p.suffix.lower()
    if suf in (".png", ".jpg", ".jpeg", ".webp"):
        try:
            from PIL import Image
            with Image.open(p) as im:
                meta["img"] = f"{im.size[0]}x{im.size[1]} {im.mode}"
        except Exception:
            pass
    elif suf == ".zip":
        try:
            with zipfile.ZipFile(p) as zf:
                names = zf.namelist()
                meta["zip_files"] = len(names)
                meta["sample"] = names[:15]
        except Exception:
            pass
    elif suf in (".glb", ".gltf", ".vrm"):
        meta["type"] = suf.lstrip(".")
    return meta


def tool_read(paths: list[str] | str, line_range: str = "", max_chars: int = DEFAULT_MAX_CHARS) -> str:
    plist = [paths] if isinstance(paths, str) else list(paths)
    start_l, end_l = 1, 0
    if line_range and "-" in line_range:
        a, b = line_range.split("-", 1)
        start_l = max(1, int(a or 1))
        end_l = int(b) if b.strip().isdigit() else 0
    chunks: list[str] = []
    for raw in plist:
        try:
            p = safe_path(raw, allow_missing=False)
        except Exception as exc:
            chunks.append(err_json("not_found", str(exc)))
            continue
        if p.is_dir():
            chunks.append(f"== {rel_str(p)}/ (directory) ==")
            continue
        if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".glb", ".vrm", ".zip", ".blend", ".mp4", ".webm", ".exr"):
            chunks.append(compact_json(_binary_meta(p)))
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        lines = txt.splitlines()
        sl = lines[start_l - 1 : (end_l if end_l > 0 else len(lines))]
        numbered = "\n".join(f"{start_l + i}: {ln}" for i, ln in enumerate(sl))
        chunks.append(f"== {rel_str(p)} ({len(lines)}L) ==\n{numbered}")
    return cap_text("\n\n".join(chunks), max_chars, "pass narrower line_range like '1-120'")


def tool_find(query: str, path: str = ".", glob: str = "", context: int = 0, limit: int = 50, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    try:
        root = safe_path(path, allow_missing=False)
    except Exception as exc:
        return err_json("bad_path", str(exc))
    if HEALTH.components.get("rg") and HEALTH.components["rg"].ok:
        cmd = [RG_BIN, "-n", "--no-heading", "--max-count", str(limit), "-C", str(max(0, min(context, 5)))]
        for ig in DEFAULT_IGNORES:
            cmd += ["-g", f"!{ig}/**"]
        if glob:
            cmd += ["-g", glob]
        cmd += [query, str(root)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15, env=scrubbed_env())
        out = r.stdout.replace(str(WORKSPACE_DIR) + os.sep, "").strip()
        return cap_text(out or "(no matches)", max_chars, "narrow glob or path")
    rx = re.compile(query)
    hits: list[str] = []
    for p in root.rglob("*"):
        if not p.is_file() or any(part in DEFAULT_IGNORES for part in p.parts):
            continue
        if glob and not fnmatch.fnmatch(p.name, glob):
            continue
        try:
            for idx, ln in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if rx.search(ln):
                    hits.append(f"{rel_str(p)}:{idx}: {ln[:200]}")
                    if len(hits) >= limit:
                        return cap_text("\n".join(hits), max_chars, "narrow query or glob")
        except Exception:
            pass
    return cap_text("\n".join(hits) or "(no matches)", max_chars)


def _post_edit_hook(changed_paths: list[str], quick_lint_fn: Any = None) -> list[str]:
    notes: list[str] = []
    for rel in changed_paths:
        if rel.endswith(".py") and (rel.startswith("scenes/") or rel.startswith("kit/")):
            p = WORKSPACE_DIR / rel
            try:
                ast.parse(p.read_text(encoding="utf-8"), filename=rel)
                notes.append(f"syntax_ok:{rel}")
                if rel.startswith("scenes/") and quick_lint_fn is not None:
                    notes.append(quick_lint_fn(rel))
            except SyntaxError as exc:
                notes.append(f"syntax_err:{rel}:{exc.lineno}:{exc.msg}")
    return notes


def tool_edit(ops: list[dict[str, Any]], quick_lint_fn: Any = None) -> str:
    """Batch text edits: write, patch, insert, delete_lines + deterministic post-edit hook."""
    results: list[str] = []
    changed: list[str] = []
    for item in ops:
        op = item.get("op", "")
        raw_path = item.get("path", "")
        try:
            p = safe_path(raw_path, allow_missing=(op == "write"))
            rel = rel_str(p)
            if op == "write":
                p.parent.mkdir(parents=True, exist_ok=True)
                content = str(item.get("content", ""))
                p.write_text(content, encoding="utf-8")
                results.append(f"write:{rel}:{len(content)}B")
                changed.append(rel)
            elif op == "patch":
                txt = p.read_text(encoding="utf-8")
                old, new = str(item.get("old", "")), str(item.get("new", ""))
                cnt = txt.count(old)
                if cnt != 1:
                    return err_json("patch_mismatch", f"{rel}: old matched {cnt} times (need 1)", "read exact lines and retry")
                p.write_text(txt.replace(old, new, 1), encoding="utf-8")
                results.append(f"patch:{rel}:ok")
                changed.append(rel)
            elif op == "insert":
                lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
                line_no = max(1, int(item.get("line", len(lines) + 1)))
                ins = str(item.get("content", ""))
                if ins and not ins.endswith("\n"):
                    ins += "\n"
                lines.insert(line_no - 1, ins)
                p.write_text("".join(lines), encoding="utf-8")
                results.append(f"insert:{rel}:L{line_no}")
                changed.append(rel)
            elif op == "delete_lines":
                lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
                s = max(1, int(item.get("start", 1)))
                e = min(len(lines), int(item.get("end", s)))
                del lines[s - 1 : e]
                p.write_text("".join(lines), encoding="utf-8")
                results.append(f"delete_lines:{rel}:L{s}-{e}")
                changed.append(rel)
            else:
                return err_json("bad_op", f"unknown edit op: {op}", "use write|patch|insert|delete_lines")
        except Exception as exc:
            return err_json("edit_failed", f"{raw_path}: {exc}")

    if changed:
        schedule_autosave()
    hooks = _post_edit_hook(changed, quick_lint_fn=quick_lint_fn)
    return compact_json({"ok": True, "ops": results, **({"hooks": hooks} if hooks else {})})
