"""Workspace file ops (mv/cp/rm/zip/unzip/fetch/link), pins, and git MCP tool implementations."""
from __future__ import annotations

import shutil
import time
import zipfile
from pathlib import Path
from typing import Any

import httpx

from .config import DEFAULT_MAX_CHARS, WORKSPACE_DIR
from .git_ops import (
    autosave_now,
    _ACTIVE_BRANCH_FILE,
    check_commit_guard,
    current_branch,
    run_git,
    schedule_autosave,
)
from .utils import (
    cap_text,
    compact_json,
    create_download_link,
    err_json,
    load_pins,
    rel_str,
    safe_path,
    save_pins,
)

DEFAULT_IGNORES = {".git", ".cache", "node_modules", "__pycache__", ".studio"}
MAX_ZIP_FILES = 1000
MAX_ZIP_BYTES = 200 * 1024 * 1024


def safe_unzip(zip_path: Path, dest_dir: Path, overwrite: bool = True) -> dict[str, Any]:
    """Extract zip with zip-slip protection, file-count cap, and total-bytes cap."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_res = dest_dir.resolve()
    ws_res = WORKSPACE_DIR.resolve()
    extracted, skipped, total_bytes = 0, 0, 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_FILES:
            raise ValueError(f"zip has {len(infos)} files > limit {MAX_ZIP_FILES}")
        for info in infos:
            if info.is_dir():
                continue
            target = (dest_res / info.filename).resolve()
            if (dest_res != target and dest_res not in target.parents) or (ws_res != target and ws_res not in target.parents):
                raise ValueError(f"zip-slip blocked: {info.filename}")
            total_bytes += info.file_size
            if total_bytes > MAX_ZIP_BYTES:
                raise ValueError(f"zip uncompressed size > {MAX_ZIP_BYTES // 1048576}MB")
            if target.exists() and not overwrite:
                skipped += 1
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted += 1
    return {"extracted": extracted, "skipped": skipped, "bytes": total_bytes, "dest": rel_str(dest_dir)}


def tool_files(op: str, src: str = "", dst: str = "", url: str = "", overwrite: bool = True) -> str:
    try:
        if op == "mkdir":
            p = safe_path(src or dst)
            p.mkdir(parents=True, exist_ok=True)
            schedule_autosave()
            return compact_json({"ok": True, "mkdir": rel_str(p)})
        if op == "mv":
            a, b = safe_path(src, allow_missing=False), safe_path(dst)
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(a), str(b))
            autosave_now()
            return compact_json({"ok": True, "mv": f"{rel_str(a)}->{rel_str(b)}"})
        if op == "cp":
            a, b = safe_path(src, allow_missing=False), safe_path(dst)
            b.parent.mkdir(parents=True, exist_ok=True)
            if a.is_dir():
                shutil.copytree(a, b, dirs_exist_ok=overwrite)
            else:
                shutil.copy2(a, b)
            schedule_autosave()
            return compact_json({"ok": True, "cp": f"{rel_str(a)}->{rel_str(b)}"})
        if op == "rm":
            a = safe_path(src, allow_missing=False)
            if a == WORKSPACE_DIR:
                return err_json("refused", "cannot delete workspace root")
            if a.is_dir():
                shutil.rmtree(a)
            else:
                a.unlink()
            autosave_now()  # a debounced save lets a crash restore bring the file back
            return compact_json({"ok": True, "rm": rel_str(a)})
        if op == "zip":
            a, b = safe_path(src, allow_missing=False), safe_path(dst or f"{Path(src).name}.zip")
            b.parent.mkdir(parents=True, exist_ok=True)
            count = 0
            with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as zf:
                if a.is_file():
                    zf.write(a, a.name)
                    count = 1
                else:
                    for p in a.rglob("*"):
                        if p.is_file() and not any(part in DEFAULT_IGNORES for part in p.parts):
                            zf.write(p, p.relative_to(a))
                            count += 1
            schedule_autosave()
            return compact_json({"ok": True, "zip": rel_str(b), "files": count, "bytes": b.stat().st_size})
        if op == "unzip":
            zp = safe_path(src, allow_missing=False)
            out_dir = safe_path(dst or ".")
            info = safe_unzip(zp, out_dir, overwrite=overwrite)
            schedule_autosave()
            return compact_json({"ok": True, **info})
        if op == "fetch":
            if not url.startswith(("http://", "https://")):
                return err_json("bad_url", "only http/https allowed")
            target = safe_path(dst or Path(url.split("?")[0]).name)
            target.parent.mkdir(parents=True, exist_ok=True)
            max_b = 50 * 1024 * 1024
            got = 0
            with httpx.stream("GET", url, follow_redirects=True, timeout=60, headers={"User-Agent": "PERIGEE-Studio-MCP/2.1"}) as resp:
                resp.raise_for_status()
                with open(target, "wb") as f:
                    for chunk in resp.iter_bytes(65536):
                        got += len(chunk)
                        if got > max_b:
                            target.unlink(missing_ok=True)
                            return err_json("too_large", "download exceeded 50MB cap")
                        f.write(chunk)
            schedule_autosave()
            return compact_json({"ok": True, "fetched": rel_str(target), "bytes": got})
        if op == "link":
            a = safe_path(src, allow_missing=False)
            if a.is_dir():
                return err_json("is_dir", "zip folder before creating download link")
            tok, ttl = create_download_link(rel_str(a))
            return compact_json({"ok": True, "path": f"/dl/{tok}", "ttl_s": ttl, "file": rel_str(a)})
        return err_json("bad_op", f"unknown files op: {op}", "use mv|cp|rm|mkdir|zip|unzip|fetch|link")
    except Exception as exc:
        return err_json("files_err", str(exc))


def tool_pin(op: str = "list", alias: str = "", path: str = "") -> str:
    pins = load_pins()
    if op == "list":
        return compact_json({"ok": True, "pins": pins})
    if op == "set":
        if not alias or not path:
            return err_json("bad_args", "alias and path required")
        try:
            p = safe_path(path, allow_missing=True)
        except Exception as exc:
            return err_json("bad_path", str(exc))
        key = alias.lstrip("@").strip()
        pins[key] = rel_str(p)
        save_pins(pins)
        schedule_autosave()
        return compact_json({"ok": True, "set": {key: pins[key]}})
    if op == "rm":
        key = alias.lstrip("@").strip()
        removed = pins.pop(key, None)
        save_pins(pins)
        schedule_autosave()
        return compact_json({"ok": True, "rm": key, "found": removed is not None})
    return err_json("bad_op", f"unknown pin op: {op}", "use list|set|rm")


def tool_git(op: str, name: str = "", msg: str = "", ref: str = "", hunks: bool = False, force: bool = False, confirm: bool = False, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    if op == "status":
        rc, out = run_git(["status", "-sb"])
        return compact_json({"ok": rc == 0, "branch": current_branch(), "status": out})
    if op == "diff":
        args = ["diff", "--stat"] if not hunks else ["diff"]
        if ref:
            args.append(ref)
        rc, out = run_git(args)
        return cap_text(out or "(clean)", max_chars, "pass hunks=false for summary")
    if op == "branch":
        if not name:
            rc, out = run_git(["branch", "--list"])
            return compact_json({"ok": rc == 0, "branches": [b.strip() for b in out.splitlines() if b.strip()]})
        bname = name if name.startswith("exp/") else f"exp/{name}"
        rc, out = run_git(["checkout", "-b", bname])
        if rc == 0:
            _ACTIVE_BRANCH_FILE.write_text(bname, encoding="utf-8")
        return compact_json({"ok": rc == 0, "branch": bname, "out": out[:200]})
    if op == "delete_branch":
        if not name or name in ("main", "master") or name.startswith("wip/"):
            return err_json("refused", "cannot delete main or wip branches")
        if name == current_branch():
            return err_json("refused", "switch to another branch first")
        rc, out = run_git(["branch", "-D", name])
        rc2, out2 = run_git(["push", "origin", "--delete", name], timeout=60)
        return compact_json({"ok": rc == 0 or rc2 == 0, "local": rc == 0, "remote": rc2 == 0, "out": (out2 if rc2 else out)[:160]})
    if op == "switch":
        if not name:
            return err_json("bad_args", "branch name required")
        rc, out = run_git(["checkout", name])
        if rc == 0:
            _ACTIVE_BRANCH_FILE.write_text(name, encoding="utf-8")
            autosave_now()
        return compact_json({"ok": rc == 0, "branch": current_branch(), "out": out[:200]})
    if op in ("commit", "snapshot"):
        if not force:
            viols = check_commit_guard()
            if viols:
                return compact_json({"ok": False, "err": "commit_guard", "violations": viols, "fix": "fix files or pass force=true"})
        run_git(["add", "-A"])
        cmsg = msg or f"studio snapshot {time.strftime('%Y-%m-%d %H:%M')}"
        rc, out = run_git(["commit", "-m", cmsg])
        if rc != 0 and "nothing to commit" not in out:
            return err_json("commit_err", out)
        autosave_now()
        pushed = ""
        if op == "snapshot":
            rc_p, out_p = run_git(["push", "-u", "origin", current_branch()], timeout=90)
            pushed = "ok" if rc_p == 0 else out_p[:200]
        return compact_json({"ok": True, "branch": current_branch(), "commit": cmsg, **({"push": pushed} if op == "snapshot" else {})})
    if op == "push":
        br = current_branch()
        if force and br == "main":
            return err_json("protected", "force-push to main is forbidden")
        rc, out = run_git(["push", "-u", "origin", br], timeout=90)
        return compact_json({"ok": rc == 0, "branch": br, "out": out[:200]})
    if op == "log":
        rc, out = run_git(["log", "-n", "15", "--oneline"])
        return cap_text(out or "(no commits)", max_chars)
    if op == "rollback":
        br = current_branch()
        if br == "main":
            return err_json("protected", "cannot reset main directly", "switch to an exp/ branch")
        target = ref or "HEAD~1"
        rc, out = run_git(["reset", "--hard", target])
        if rc == 0:
            autosave_now()  # otherwise a crash restore resurrects what the rollback removed
        return compact_json({"ok": rc == 0, "branch": br, "reset_to": target, "out": out[:200]})
    if op == "merge":
        br = current_branch()
        if br == "main" and not confirm:
            return err_json("confirm_required", "merging into main requires confirm=true")
        if not name:
            return err_json("bad_args", "source branch name required")
        rc, out = run_git(["merge", "--no-ff", name, "-m", f"merge {name} into {br}"])
        if rc == 0:
            autosave_now()
        return compact_json({"ok": rc == 0, "out": out[:300]})
    return err_json("bad_op", f"unknown git op: {op}", "use status|diff|branch|switch|commit|push|snapshot|log|rollback|merge|delete_branch")
