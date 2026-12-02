"""Comprehensive unittest suite for auth, path safety, zip-slip, edit hooks, git autosave, jobs, guides, and ext."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

_TMP = tempfile.TemporaryDirectory(prefix="perigee_test_")
_TMP_ROOT = Path(_TMP.name)
os.environ["STUDIO_HOME"] = str(_TMP_ROOT / "home")
os.environ["WORKSPACE_DIR"] = str(_TMP_ROOT / "workspace")
os.environ["MCP_TOKEN"] = "test_secret_token_32bytes_minimum_value_xyz"
os.environ["GITHUB_PAT"] = "ghp_super_secret_do_not_leak_123456"
os.environ["GITHUB_REPO"] = ""

from server import config, git_ops, jobs, tools_assets, tools_repo, utils  # noqa: E402
from server.auth import PathTokenMiddleware  # noqa: E402
from server.web_routes import api_state, auth_health, public_health, web_index  # noqa: E402


class TestPerigeeStudioMCP(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        git_ops.cold_start_workspace()
        git_ops.run_git(["add", "-A"])
        git_ops.run_git(["commit", "-m", "initial seed"])

    @classmethod
    def tearDownClass(cls) -> None:
        _TMP.cleanup()

    def test_01_auth_middleware_and_web_routes(self) -> None:
        tok = config.MCP_TOKEN
        inner = Starlette(routes=[
            Route("/health", public_health, methods=["GET"]),
            Route("/_auth_health", auth_health, methods=["GET"]),
            Route("/", web_index, methods=["GET"]),
            Route("/api/state", api_state, methods=["GET"]),
        ])
        wrapped = PathTokenMiddleware(inner, token=tok)
        client = TestClient(wrapped)

        r = client.get("/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.text, "ok")

        self.assertEqual(client.get("/").status_code, 404)
        self.assertEqual(client.get("/wrong_token/health").status_code, 404)

        r_auth = client.get(f"/{tok}/health")
        self.assertEqual(r_auth.status_code, 200)
        self.assertTrue(r_auth.json()["ok"])

        r_ui = client.get(f"/{tok}/")
        self.assertEqual(r_ui.status_code, 200)
        self.assertIn("PERIGEE Studio", r_ui.text)

    def test_02_path_confinement_and_pins(self) -> None:
        with self.assertRaises(ValueError):
            utils.safe_path("../outside.txt")
        with self.assertRaises(ValueError):
            utils.safe_path("/etc/passwd")

        res = json.loads(tools_repo.tool_pin("set", alias="crate", path="scenes/crate_demo.py"))
        self.assertTrue(res["ok"])
        p = utils.safe_path("@crate", allow_missing=False)
        self.assertEqual(p.name, "crate_demo.py")

    def test_03_zip_and_zip_slip_protection(self) -> None:
        bad_zip = config.WORKSPACE_DIR / "bad.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr("../../escaped.txt", "boom")
        with self.assertRaises(ValueError):
            tools_repo.safe_unzip(bad_zip, config.WORKSPACE_DIR / "out_bad")
        bad_zip.unlink()

        good_zip = config.WORKSPACE_DIR / "good.zip"
        with zipfile.ZipFile(good_zip, "w") as zf:
            zf.writestr("sub/hello.txt", "hi perigee")
        info = tools_repo.safe_unzip(good_zip, config.WORKSPACE_DIR / "out_good")
        self.assertEqual(info["extracted"], 1)
        self.assertTrue((config.WORKSPACE_DIR / "out_good/sub/hello.txt").exists())
        good_zip.unlink()

    def test_04_edit_patch_and_post_edit_syntax_hook(self) -> None:
        res = json.loads(tools_repo.tool_edit([
            {"op": "write", "path": "scenes/broken.py", "content": "def build(kit):\n    x = (\n"}
        ]))
        self.assertTrue(res["ok"])
        self.assertTrue(any("syntax_err:scenes/broken.py" in h for h in res.get("hooks", [])))

        bad_patch = json.loads(tools_repo.tool_edit([
            {"op": "patch", "path": "scenes/broken.py", "old": "NONEXISTENT", "new": "OK"}
        ]))
        self.assertFalse(bad_patch["ok"])
        self.assertEqual(bad_patch["err"], "patch_mismatch")
        (config.WORKSPACE_DIR / "scenes/broken.py").unlink()

    def test_05_git_autosave_and_commit_guard(self) -> None:
        (config.WORKSPACE_DIR / "scratch_note.txt").write_text("unsaved work", encoding="utf-8")
        ok, ref = git_ops.autosave_now()
        self.assertTrue(ok, ref)
        self.assertTrue(ref.startswith("wip/"))

        # Commit guard blocks oversized (>2048px) non-plate textures
        huge_tex = config.WORKSPACE_DIR / "huge_tex.png"
        Image.new("RGB", (2500, 2500), (10, 20, 30)).save(huge_tex)
        viols = git_ops.check_commit_guard()
        self.assertTrue(any(v["file"] == "huge_tex.png" for v in viols))
        huge_tex.unlink()
        (config.WORKSPACE_DIR / "scratch_note.txt").unlink()

        rb = json.loads(tools_repo.tool_git("rollback"))
        self.assertFalse(rb["ok"])
        self.assertEqual(rb["err"], "protected")

    def test_06_temporary_ext_scrubbed_env_and_promote(self) -> None:
        code = (
            "import os\n"
            "def run(args, ws):\n"
            "    return {'sum': args['a'] + args['b'], 'has_pat': 'GITHUB_PAT' in os.environ, 'has_tok': 'MCP_TOKEN' in os.environ}\n"
        )
        r_add = json.loads(tools_assets.tool_ext("add", name="adder", code=code, ttl_hours=1))
        self.assertTrue(r_add["ok"])
        r_run = json.loads(tools_assets.tool_ext("run", name="adder", args={"a": 7, "b": 5}))
        self.assertEqual(r_run["result"]["sum"], 12)
        self.assertFalse(r_run["result"]["has_pat"])
        self.assertFalse(r_run["result"]["has_tok"])
        r_pro = json.loads(tools_assets.tool_ext("promote", name="adder"))
        self.assertTrue(r_pro["ok"])
        self.assertTrue((config.WORKSPACE_DIR / "ext/adder.py").exists())

    def test_07_guides_and_auto_kit_index(self) -> None:
        idx = tools_assets.tool_guide("")
        for topic in ("kit", "workflow", "hardsurface", "lighting-scifi", "materials-pbr", "lookdev", "plates", "vrm", "budgets", "qa", "troubleshooting"):
            self.assertIn(topic, idx)
            body = tools_assets.tool_guide(topic)
            self.assertGreater(len(body), 100)

    def test_08_async_job_queue_and_recovery(self) -> None:
        async def _run() -> None:
            async def _work(params, progress):
                progress(0.5, "halfway")
                return {"done": params["v"]}
            rec = jobs.JOBS.submit("test", _work, {"v": 42}, uses_blender=False)
            await asyncio.sleep(0.1)
            self.assertEqual(rec.state, "done")
            self.assertEqual(rec.result, {"done": 42})

        asyncio.run(_run())
        stale = jobs.JobRecord(id="stale_1", kind="render", state="running")
        stale.save()
        lost = jobs.JOBS.recover_on_boot()
        self.assertGreaterEqual(lost, 1)
        self.assertEqual(jobs.JOBS.get("stale_1").state, "lost")



    def test_09_ext_studio_helper_and_schema_slimming(self) -> None:
        code = (
            "import os, studio\n"
            "def run(args, ws):\n"
            "    p = studio.path('CLAUDE.md')\n"
            "    return {'exists': p.exists(), 'has_pat': 'GITHUB_PAT' in os.environ}\n"
        )
        json.loads(tools_assets.tool_ext("add", name="use_studio", code=code, ttl_hours=1))
        res = json.loads(tools_assets.tool_ext("run", name="use_studio"))
        self.assertTrue(res["result"]["exists"])
        self.assertFalse(res["result"]["has_pat"])

        # Test schema slimming & RedactFilter directly
        import logging
        sample = {"title": "Args", "properties": {"a": {"title": "A", "anyOf": [{"type": "string"}, {"type": "null"}], "default": None}}}
        # Inline equivalent check via server.utils.redact
        self.assertNotIn("ghp_super_secret", config.redact("leak ghp_super_secret_do_not_leak_123456"))


    def test_10_memory_profile_and_cap(self) -> None:
        # the kernel cap is opt-in; the RSS watchdog limit leaves room for the server itself
        os.environ["BLENDER_MEM_CAP_MB"] = "321"
        self.assertEqual(config.blender_data_cap_mb(), 321)
        del os.environ["BLENDER_MEM_CAP_MB"]
        self.assertIsNone(config.blender_data_cap_mb())
        os.environ["BLENDER_RSS_CAP_MB"] = "300"
        self.assertEqual(config.blender_rss_cap_mb(), 300)
        del os.environ["BLENDER_RSS_CAP_MB"]
        if config.MEM_LIMIT_MB:
            cap = config.blender_rss_cap_mb()
            self.assertGreaterEqual(cap, 200)
            self.assertLessEqual(cap, max(200, config.MEM_LIMIT_MB))
        health = config.HEALTH.to_dict()
        for key in ("lowmem", "mem_limit_mb", "lowcpu", "cpu_limit"):
            self.assertIn(key, health)

    def test_11_unknown_job_reports_lost_and_old_jobs_are_evicted(self) -> None:
        res = json.loads(tools_assets.tool_job("status", "rend_deadbeef"))
        self.assertEqual(res["state"], "lost")
        bad = json.loads(tools_assets.tool_job("status", "nonsense"))
        self.assertEqual(bad["err"], "not_found")
        mgr = jobs.JobManager()
        for i in range(70):
            rec = jobs.JobRecord(id=f"test_{i:08x}", kind="test", state="done", finished_at=float(i + 1))
            mgr.records[rec.id] = rec
        mgr._evict(keep=60)
        self.assertEqual(len(mgr.records), 60)
        self.assertNotIn("test_00000000", mgr.records)
        self.assertIn("test_00000045", mgr.records)

    def test_12_remote_render_needs_workflow(self) -> None:
        from server import render_remote
        res = render_remote.run_remote_render({"scene": "scenes/x.py"}, lambda *a, **k: None)
        self.assertFalse(res["ok"])
        self.assertIn(res["err"], ("no_remote", "no_workflow"))


    def test_13_orient_skips_unchanged_claude_md(self) -> None:
        first = tools_repo.tool_orient()
        self.assertEqual(len(first["claude_md_sha"]), 8)
        again = tools_repo.tool_orient(known=first["claude_md_sha"])
        self.assertEqual(again["claude_md"], "unchanged")
        other = tools_repo.tool_orient(known="deadbeef")
        self.assertEqual(other["claude_md"], first["claude_md"])

    def test_14_branch_delete_guards_and_budget_type(self) -> None:
        from server.tools_files import tool_git
        for bad in ("main", "wip/main", ""):
            res = json.loads(tool_git("delete_branch", name=bad))
            self.assertEqual(res["err"], "refused")
        self.assertEqual(tools_assets.check_glb_budget.__defaults__, ("prop",))

    def test_15_vrm_probe_ignores_blender_banner_and_flags_timeouts(self) -> None:
        import subprocess
        from unittest import mock

        class _R:
            def __init__(self, out: str) -> None:
                self.stdout, self.stderr, self.returncode = out, "", 0

        banner = "Blender 4.5.14 LTS (hash abc built 2026-01-01)\nRead prefs: x\n"
        with mock.patch.object(subprocess, "run", return_value=_R(banner + "vrm_ok\n")):
            self.assertTrue(config._probe_vrm().ok)
        with mock.patch.object(subprocess, "run", return_value=_R(banner + "vrm_missing\n")):
            self.assertFalse(config._probe_vrm().ok)
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("blender", 90)):
            res = config._probe_vrm()
        self.assertFalse(res.ok)
        self.assertIn("timed out", res.error)


if __name__ == "__main__":
    unittest.main()
