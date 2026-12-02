"""Opt-in remote renders on GitHub Actions: push the working tree to a render/<id> branch; the workflow renders and commits results back."""
from __future__ import annotations

import json
import os
import secrets
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from .config import GITHUB_PAT, GITHUB_REPO, WORKSPACE_DIR
from .git_ops import run_git

REQUEST_REL = ".studio/render_request.json"
RESULT_REL = ".studio/remote_result.json"
WORKFLOW_REL = ".github/workflows/render.yml"
POLL_S = float(os.environ.get("REMOTE_POLL_S", "15"))
MAX_WAIT_S = float(os.environ.get("REMOTE_MAX_WAIT_S", str(20 * 60)))

Progress = Callable[..., None]


def remote_ready() -> bool:
    """True when remote renders can work: GitHub credentials plus the workflow file in the workspace repo."""
    return bool(GITHUB_REPO and GITHUB_PAT and (WORKSPACE_DIR / WORKFLOW_REL).exists())


def _remote_sha(branch: str) -> str:
    rc, out = run_git(["ls-remote", "origin", f"refs/heads/{branch}"], timeout=60)
    if rc != 0 or not out.strip():
        return ""
    return out.split()[0]


def _push_snapshot(branch: str, rid: str) -> tuple[str, str]:
    """Commit the working tree plus the request file (temporary index, HEAD untouched) and push it as a new branch."""
    rc_h, parent = run_git(["rev-parse", "HEAD"])
    parent_args = ["-p", parent.strip()] if rc_h == 0 and len(parent.strip()) == 40 else []
    with tempfile.NamedTemporaryFile(prefix="studio_ridx_", delete=False) as tf:
        tmp_idx = tf.name
    os.unlink(tmp_idx)
    env = {"GIT_INDEX_FILE": tmp_idx}
    try:
        for args in (["add", "-A"], ["add", "-f", REQUEST_REL]):
            rc, out = run_git(args, extra_env=env)
            if rc != 0:
                return "", out
        if (WORKSPACE_DIR / ".cache" / "polyhaven").exists():
            run_git(["add", "-f", ".cache/polyhaven"], extra_env=env)  # ignored by git, but the remote scene needs it
        rc, tree = run_git(["write-tree"], extra_env=env)
        if rc != 0:
            return "", tree
        rc, commit = run_git(["commit-tree", tree.strip(), *parent_args, "-m", f"remote render {rid}"], extra_env=env)
        if rc != 0:
            return "", commit
        cid = commit.strip()
        rc, out = run_git(["push", "origin", f"{cid}:refs/heads/{branch}"], timeout=180)
        if rc != 0:
            return "", out
        return cid, ""
    finally:
        if os.path.exists(tmp_idx):
            os.unlink(tmp_idx)


def _extract_results(ref: str) -> tuple[bool, str]:
    """Copy plates/ and the result json from the fetched render branch into the workspace."""
    paths = []
    for p in ("plates", RESULT_REL):
        rc, out = run_git(["ls-tree", "--name-only", ref, "--", p])
        if rc == 0 and out.strip():
            paths.append(p)
    if RESULT_REL not in paths:
        return False, "render branch has no result file"
    import subprocess
    from .git_ops import _git_env

    with tempfile.NamedTemporaryFile(prefix="studio_rarch_", suffix=".tar", delete=False) as tf:
        tar_path = tf.name
    try:
        with open(tar_path, "wb") as fh:
            r = subprocess.run(
                ["git", "archive", "--format=tar", ref, "--", *paths],
                cwd=str(WORKSPACE_DIR), stdout=fh, stderr=subprocess.PIPE, env=_git_env(), timeout=300,
            )
        if r.returncode != 0:
            return False, (r.stderr or b"").decode("utf-8", "ignore")[:200]
        with tarfile.open(tar_path) as tar:
            try:
                tar.extractall(WORKSPACE_DIR, filter="data")
            except TypeError:  # Python < 3.11.4 has no extraction filters
                tar.extractall(WORKSPACE_DIR)
        return True, ""
    finally:
        if os.path.exists(tar_path):
            os.unlink(tar_path)


def run_remote_render(params: dict[str, Any], progress: Progress) -> dict[str, Any]:
    if not (GITHUB_REPO and GITHUB_PAT):
        return {"ok": False, "err": "no_remote", "msg": "GITHUB_REPO and GITHUB_PAT must be set", "fix": "set both secrets on the host"}
    if not (WORKSPACE_DIR / WORKFLOW_REL).exists():
        return {
            "ok": False, "err": "no_workflow",
            "msg": f"{WORKFLOW_REL} is missing in the workspace repo",
            "fix": "add ops/render.yml from the server repo to the workspace repo as .github/workflows/render.yml",
        }
    rid = secrets.token_hex(4)
    branch = f"render/{rid}"
    req_file = WORKSPACE_DIR / REQUEST_REL
    req_file.parent.mkdir(parents=True, exist_ok=True)
    req_file.write_text(json.dumps({"op": "render", **params, "id": rid}), encoding="utf-8")
    progress(0.05, "pushing scene to GitHub")
    try:
        cid, err = _push_snapshot(branch, rid)
    finally:
        req_file.unlink(missing_ok=True)
    if not cid:
        return {"ok": False, "err": "push_failed", "msg": err[:200]}

    t0 = time.monotonic()
    done_sha = ""
    while time.monotonic() - t0 < MAX_WAIT_S:
        time.sleep(POLL_S)
        elapsed = time.monotonic() - t0
        progress(min(0.9, 0.1 + elapsed / 600.0), f"GitHub Actions rendering ({int(elapsed)}s)")
        sha = _remote_sha(branch)
        if sha and sha != cid:
            done_sha = sha
            break
    if not done_sha:
        return {"ok": False, "err": "timeout", "msg": "no result yet; check the Actions tab of the workspace repo", "branch": branch}

    rc, out = run_git(["fetch", "--depth=1", "origin", f"refs/heads/{branch}:refs/remotes/origin/{branch}"], timeout=180)
    if rc != 0:
        return {"ok": False, "err": "fetch_failed", "msg": out[:200], "branch": branch}
    ok, msg = _extract_results(f"origin/{branch}")
    result: dict[str, Any] = {"ok": False, "err": "no_result", "msg": msg}
    res_path = WORKSPACE_DIR / RESULT_REL
    if ok and res_path.exists():
        try:
            result = json.loads(res_path.read_text(encoding="utf-8"))
        except Exception as exc:
            result = {"ok": False, "err": "bad_result", "msg": str(exc)[:120]}
        res_path.unlink(missing_ok=True)
    run_git(["push", "origin", "--delete", branch], timeout=60)
    run_git(["update-ref", "-d", f"refs/remotes/origin/{branch}"])
    result["remote"] = "github-actions"
    return result
