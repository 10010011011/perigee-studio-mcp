"""Runs inside the GitHub Actions render workflow: same Blender code path as the server, via the bpy module."""
from __future__ import annotations

import json
import runpy
import shutil
import sys
import traceback
from pathlib import Path

ws = Path.cwd()
srv = Path(__file__).resolve().parent.parent
req_path = ws / ".studio" / "render_request.json"
out_path = ws / ".studio" / "remote_result.json"
cache = ws / ".cache"
res_path = cache / "remote_res.json"

try:
    req = json.loads(req_path.read_text(encoding="utf-8"))
    cache.mkdir(parents=True, exist_ok=True)
    budgets = ws / "budgets.json"
    req.update({
        "workspace": str(ws),
        "cache_dir": str(cache),
        "result_path": str(res_path),
        "ffmpeg": shutil.which("ffmpeg") or "ffmpeg",
        "lowmem": False,
        "budgets": json.loads(budgets.read_text(encoding="utf-8")) if budgets.exists() else {},
    })
    run_req = cache / "remote_req.json"
    run_req.write_text(json.dumps(req), encoding="utf-8")
    sys.path.insert(0, str(srv / "blender"))
    sys.argv = ["runner.py", "--", str(run_req)]
    runpy.run_path(str(srv / "blender" / "runner.py"), run_name="__main__")
    out = json.loads(res_path.read_text(encoding="utf-8")) if res_path.exists() else {"ok": False, "err": "no_result"}
except SystemExit as exc:
    out = {"ok": False, "err": "exit", "msg": f"runner exited with {exc.code}"}
except Exception:
    out = {"ok": False, "err": "remote_error", "msg": traceback.format_exc()[-400:]}

out_path.parent.mkdir(parents=True, exist_ok=True)
out_path.write_text(json.dumps(out), encoding="utf-8")
print(json.dumps(out)[:500])
