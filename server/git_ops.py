"""Git CLI wrapper using GIT_ASKPASS, cold-start recovery, debounced wip/<branch> autosave, and commit guard."""
from __future__ import annotations

import asyncio
import os
import shutil
import stat
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import (
    AUTOSAVE_DEBOUNCE_S,
    GITHUB_PAT,
    GITHUB_REPO,
    GIT_USER_EMAIL,
    GIT_USER_NAME,
    HEALTH,
    HOME_DIR,
    KIT_SRC_DIR,
    SEED_DIR,
    WORKSPACE_DIR,
    load_budgets,
    redact,
    scrubbed_env,
)

_ASKPASS_PATH = HOME_DIR / ".studio_askpass.sh"
_AUTOSAVE_TASK: asyncio.Task[Any] | None = None
_ACTIVE_BRANCH_FILE = HOME_DIR / ".studio_last_branch"


def _ensure_askpass() -> Path:
    _ASKPASS_PATH.parent.mkdir(parents=True, exist_ok=True)
    script = '#!/bin/sh\ncase "$1" in\n  *Username*) echo "x-access-token" ;;\n  *) printf "%s" "$STUDIO_GIT_PAT" ;;\nesac\n'
    _ASKPASS_PATH.write_text(script, encoding="utf-8")
    _ASKPASS_PATH.chmod(stat.S_IRWXU)
    return _ASKPASS_PATH


def _git_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = scrubbed_env({
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_AUTHOR_NAME": GIT_USER_NAME,
        "GIT_AUTHOR_EMAIL": GIT_USER_EMAIL,
        "GIT_COMMITTER_NAME": GIT_USER_NAME,
        "GIT_COMMITTER_EMAIL": GIT_USER_EMAIL,
    })
    if GITHUB_PAT:
        env["GIT_ASKPASS"] = str(_ensure_askpass())
        env["STUDIO_GIT_PAT"] = GITHUB_PAT
    if extra:
        env.update(extra)
    return env


def run_git(args: list[str], cwd: Path | None = None, timeout: int = 60, extra_env: dict[str, str] | None = None) -> tuple[int, str]:
    try:
        r = subprocess.run(
            ["git", *args],
            cwd=str(cwd or WORKSPACE_DIR),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=_git_env(extra_env),
        )
        out = ((r.stdout or "") + ("\n" + r.stderr if r.stderr else "")).strip()
        return r.returncode, redact(out)
    except Exception as exc:
        return 1, redact(str(exc))


def current_branch() -> str:
    rc, out = run_git(["rev-parse", "--abbrev-ref", "HEAD"])
    return out.strip() if rc == 0 and out.strip() else "main"


def is_dirty() -> bool:
    rc, out = run_git(["status", "--porcelain"])
    return rc == 0 and bool(out.strip())


def seed_workspace_if_missing() -> list[str]:
    """Seed starter files and kit/ into workspace on first boot without overwriting existing user files."""
    seeded: list[str] = []
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
    if SEED_DIR.exists():
        for src in SEED_DIR.rglob("*"):
            if src.is_file():
                rel = src.relative_to(SEED_DIR)
                dst = WORKSPACE_DIR / rel
                if not dst.exists():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
                    seeded.append(rel.as_posix())
    if KIT_SRC_DIR.exists():
        dst_kit = WORKSPACE_DIR / "kit"
        if not dst_kit.exists():
            shutil.copytree(KIT_SRC_DIR, dst_kit)
            seeded.append("kit/")
    (WORKSPACE_DIR / ".cache").mkdir(parents=True, exist_ok=True)
    (WORKSPACE_DIR / ".studio" / "jobs").mkdir(parents=True, exist_ok=True)
    return seeded


def cold_start_workspace() -> dict[str, Any]:
    """Blobless shallow clone of private project repo (or local git init if unconfigured) + wip/<branch> recovery."""
    WORKSPACE_DIR.parent.mkdir(parents=True, exist_ok=True)
    info: dict[str, Any] = {"cloned": False, "seeded": [], "restored_wip": False}

    if not (WORKSPACE_DIR / ".git").exists():
        if GITHUB_REPO and GITHUB_PAT:
            url = f"https://github.com/{GITHUB_REPO}.git"
            if WORKSPACE_DIR.exists() and any(WORKSPACE_DIR.iterdir()):
                shutil.rmtree(WORKSPACE_DIR)
            rc, out = run_git(["clone", "--filter=blob:none", "--depth=20", url, str(WORKSPACE_DIR)], cwd=WORKSPACE_DIR.parent, timeout=120)
            if rc == 0:
                info["cloned"] = True
            else:
                WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
                run_git(["init", "-b", "main"])
                info["clone_err"] = out[:200]
        else:
            WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)
            run_git(["init", "-b", "main"])

    # Restore last active branch if recorded
    if _ACTIVE_BRANCH_FILE.exists():
        last_br = _ACTIVE_BRANCH_FILE.read_text(encoding="utf-8").strip()
        if last_br and last_br != current_branch():
            run_git(["checkout", last_br])

    # Check if remote wip/<branch> autosave is newer than HEAD
    br = current_branch()
    if GITHUB_REPO and GITHUB_PAT:
        rc_f, _ = run_git(["fetch", "--depth=1", "origin", f"refs/heads/wip/{br}:refs/remotes/origin/wip/{br}"])
        if rc_f == 0:
            rc_t1, head_ts = run_git(["log", "-1", "--format=%ct", "HEAD"])
            rc_t2, wip_ts = run_git(["log", "-1", "--format=%ct", f"origin/wip/{br}"])
            if rc_t1 == 0 and rc_t2 == 0 and int(wip_ts or 0) > int(head_ts or 0):
                rc_co, _ = run_git(["checkout", f"origin/wip/{br}", "--", "."])
                if rc_co == 0:
                    HEALTH.autosave_restored = True
                    HEALTH.autosave_restore_msg = f"restored working tree from wip/{br}"
                    HEALTH.last_autosave = "restored " + datetime.now(timezone.utc).strftime("%H:%M:%SZ")
                    info["restored_wip"] = True

    info["seeded"] = seed_workspace_if_missing()
    return info


def autosave_now() -> tuple[bool, str]:
    """Snapshot working tree via temporary index + git commit-tree and push to refs/heads/wip/<branch>."""
    if not (WORKSPACE_DIR / ".git").exists():
        return False, "not a git repo"
    br = current_branch()
    rc_h, parent = run_git(["rev-parse", "HEAD"])
    parent_args = ["-p", parent.strip()] if rc_h == 0 and len(parent.strip()) == 40 else []

    with tempfile.NamedTemporaryFile(prefix="studio_idx_", delete=False) as tf:
        tmp_idx = tf.name
    try:
        os.unlink(tmp_idx)
        env = {"GIT_INDEX_FILE": tmp_idx}
        rc_a, out_a = run_git(["add", "-A"], extra_env=env)
        if rc_a != 0:
            return False, out_a
        rc_t, tree = run_git(["write-tree"], extra_env=env)
        if rc_t != 0:
            return False, tree
        msg = f"wip autosave {datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}"
        rc_c, commit = run_git(["commit-tree", tree.strip(), *parent_args, "-m", msg], extra_env=env)
        if rc_c != 0:
            return False, commit
        cid = commit.strip()
        run_git(["update-ref", f"refs/heads/wip/{br}", cid])
        if GITHUB_REPO and GITHUB_PAT:
            rc_p, out_p = run_git(["push", "-f", "origin", f"{cid}:refs/heads/wip/{br}"], timeout=60)
            if rc_p != 0:
                return False, out_p
        HEALTH.last_autosave = datetime.now(timezone.utc).strftime("%H:%M:%SZ")
        return True, f"wip/{br}@{cid[:7]}"
    finally:
        if os.path.exists(tmp_idx):
            os.unlink(tmp_idx)


def schedule_autosave() -> None:
    """Debounce autosave ~60s after any mutating tool call."""
    global _AUTOSAVE_TASK
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if _AUTOSAVE_TASK and not _AUTOSAVE_TASK.done():
        _AUTOSAVE_TASK.cancel()

    async def _delayed() -> None:
        try:
            await asyncio.sleep(AUTOSAVE_DEBOUNCE_S)
            await asyncio.to_thread(autosave_now)
        except asyncio.CancelledError:
            pass

    _AUTOSAVE_TASK = loop.create_task(_delayed())


def check_commit_guard() -> list[dict[str, Any]]:
    """Refuse oversized files, high-res textures, or .cache/.blend commits."""
    budgets = load_budgets()
    max_bytes = int(budgets.get("commit_max_file_mb", 25)) * 1024 * 1024
    max_tex = int(budgets.get("max_texture_px", 2048))
    rc, out = run_git(["status", "--porcelain"])
    if rc != 0:
        return []
    violations: list[dict[str, Any]] = []
    for line in out.splitlines():
        if not line or line.startswith(" D"):
            continue
        rel = line[3:].strip().split(" -> ")[-1].strip('"')
        p = WORKSPACE_DIR / rel
        if not p.is_file():
            continue
        if rel.startswith(".cache/") or p.suffix.lower() == ".blend":
            violations.append({"file": rel, "err": "forbidden_cache", "fix": "add to .gitignore"})
            continue
        sz = p.stat().st_size
        if sz > max_bytes:
            violations.append({"file": rel, "err": f"size {round(sz/1048576,1)}MB>{budgets['commit_max_file_mb']}MB", "fix": "compress or downscale"})
        if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and not rel.startswith("plates/"):
            try:
                from PIL import Image
                with Image.open(p) as im:
                    if max(im.size) > max_tex:
                        violations.append({"file": rel, "err": f"tex {im.size[0]}x{im.size[1]}>{max_tex}px", "fix": "resize texture"})
            except Exception:
                pass
    return violations
