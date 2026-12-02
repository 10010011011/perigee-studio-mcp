"""Configuration, environment secrets, fail-soft health checks, and secret redaction."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parent.parent
HOME_DIR = Path(os.environ.get("STUDIO_HOME", "/home/user"))
WORKSPACE_DIR = Path(os.environ.get("WORKSPACE_DIR", str(HOME_DIR / "workspace"))).resolve()
CACHE_DIR = WORKSPACE_DIR / ".cache"
STUDIO_DIR = WORKSPACE_DIR / ".studio"
JOBS_DIR = STUDIO_DIR / "jobs"
PINS_FILE = STUDIO_DIR / "pins.json"
REFS_FILE = STUDIO_DIR / "refs.json"
EXT_CACHE_DIR = CACHE_DIR / "ext"
SEED_DIR = APP_ROOT / "seed"
KIT_SRC_DIR = APP_ROOT / "kit"
GUIDES_DIR = APP_ROOT / "guides"
BLENDER_DIR = APP_ROOT / "blender"
WEB_DIR = APP_ROOT / "web"

MCP_TOKEN = os.environ.get("MCP_TOKEN", "").strip()
GITHUB_PAT = os.environ.get("GITHUB_PAT", "").strip()
GITHUB_REPO = os.environ.get("GITHUB_REPO", "").strip()
HF_TOKEN = os.environ.get("HF_TOKEN", "").strip()
GIT_USER_NAME = os.environ.get("GIT_USER_NAME", "PERIGEE Studio").strip() or "PERIGEE Studio"
GIT_USER_EMAIL = os.environ.get("GIT_USER_EMAIL", "studio@perigee.local").strip() or "studio@perigee.local"

BLENDER_BIN = os.environ.get("BLENDER_BIN", shutil.which("blender") or "/opt/blender/blender")
NODE_BIN = os.environ.get("NODE_BIN", shutil.which("node") or "node")
GLTF_TRANSFORM_BIN = os.environ.get("GLTF_TRANSFORM_BIN", shutil.which("gltf-transform") or "gltf-transform")
RG_BIN = os.environ.get("RG_BIN", shutil.which("rg") or "rg")
FFMPEG_BIN = os.environ.get("FFMPEG_BIN", shutil.which("ffmpeg") or "ffmpeg")
TOKTX_BIN = os.environ.get("TOKTX_BIN", shutil.which("toktx") or "toktx")

def _detect_mem_limit_mb() -> int | None:
    """Container RAM limit in MB: MEM_LIMIT_MB override, cgroup v2/v1, or Render's 512 MB free tier."""
    env = os.environ.get("MEM_LIMIT_MB", "").strip()
    if env.isdigit():
        return int(env)
    for p in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            raw = Path(p).read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if raw.isdigit():
            mb = int(raw) // (1024 * 1024)
            if 64 <= mb < 262144:
                return mb
    if os.environ.get("RENDER", "").strip().lower() == "true":
        return 512
    return None


MEM_LIMIT_MB = _detect_mem_limit_mb()
_LOW_ENV = os.environ.get("LOWMEM", "").strip().lower()
LOWMEM = _LOW_ENV in ("1", "true", "yes") or (_LOW_ENV == "" and MEM_LIMIT_MB is not None and MEM_LIMIT_MB < 1800)
LOWMEM_MAX_SIDE = int(os.environ.get("LOWMEM_MAX_SIDE", "1280"))


def proc_mem_mb(pid: str | int = "self") -> int:
    """Non-reclaimable memory of a process (RssAnon + RssShmem); file-backed library pages can be dropped, so they are ignored."""
    try:
        anon = vm = 0
        for ln in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
            key = ln.split(":")[0]
            if key in ("RssAnon", "RssShmem"):
                anon += int(ln.split()[1])
            elif key == "VmRSS":
                vm = int(ln.split()[1])
        return (anon or vm) // 1024
    except Exception:
        return 0


def self_rss_mb() -> int:
    return proc_mem_mb("self") or 120


def blender_data_cap_mb() -> int | None:
    """Optional kernel cap (prlimit --data) on Blender's private memory; off unless BLENDER_MEM_CAP_MB is set."""
    env = os.environ.get("BLENDER_MEM_CAP_MB", "").strip()
    return int(env) if env.isdigit() else None


def blender_rss_cap_mb() -> int | None:
    """Watchdog limit on Blender's real memory: RAM limit minus the server itself minus a safety margin."""
    env = os.environ.get("BLENDER_RSS_CAP_MB", "").strip()
    if env.isdigit():
        return int(env)
    if MEM_LIMIT_MB is None:
        return None
    return max(200, MEM_LIMIT_MB - self_rss_mb() - 60)


def _detect_cpu_limit() -> float | None:
    """CPU limit in cores: CPU_LIMIT override, cgroup v2/v1 quota, or the Render free-tier default."""
    env = os.environ.get("CPU_LIMIT", "").strip()
    try:
        if env:
            return float(env)
    except ValueError:
        pass
    try:
        parts = Path("/sys/fs/cgroup/cpu.max").read_text(encoding="utf-8").split()
        if len(parts) == 2 and parts[0].isdigit() and int(parts[1]) > 0:
            return round(int(parts[0]) / int(parts[1]), 3)
    except Exception:
        pass
    try:
        q = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read_text(encoding="utf-8"))
        p = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read_text(encoding="utf-8"))
        if q > 0 and p > 0:
            return round(q / p, 3)
    except Exception:
        pass
    if os.environ.get("RENDER", "").strip().lower() == "true" and MEM_LIMIT_MB == 512:
        return 0.15
    return None


CPU_LIMIT = _detect_cpu_limit()
LOWCPU = CPU_LIMIT is not None and CPU_LIMIT < 0.5


MAX_CACHE_BYTES = int(os.environ.get("MAX_CACHE_MB", "400" if LOWMEM else "2048")) * 1024 * 1024
MAX_UPLOAD_BYTES = int(os.environ.get("MAX_UPLOAD_MB", "100")) * 1024 * 1024
DEFAULT_MAX_CHARS = 12000
BLENDER_TIMEOUT_S = int(os.environ.get("BLENDER_TIMEOUT_S", "600"))
QUICK_LINT_TIMEOUT_S = 20
AUTOSAVE_DEBOUNCE_S = 60

DEFAULT_BUDGETS: dict[str, Any] = {
    "commit_max_file_mb": 25,
    "max_texture_px": 2048,
    "target_texture_px": 1024,
    "assets": {
        "prop": {"max_tris": 4000, "max_draws": 3, "max_tex_px": 1024},
        "ship": {"max_tris": 25000, "max_draws": 6, "max_tex_px": 1024},
        "interior": {"max_tris": 60000, "max_draws": 15, "max_tex_px": 2048},
        "character": {"max_tris": 20000, "max_draws": 5, "max_tex_px": 1024},
    },
}


@dataclass
class ComponentStatus:
    ok: bool
    version: str = ""
    error: str = ""


@dataclass
class SystemHealth:
    components: dict[str, ComponentStatus] = field(default_factory=dict)
    last_autosave: str = ""
    autosave_restored: bool = False
    autosave_restore_msg: str = ""

    def to_dict(self, queue_len: int = 0) -> dict[str, Any]:
        disk = shutil.disk_usage(WORKSPACE_DIR if WORKSPACE_DIR.exists() else "/")
        return {
            "ok": True,
            "components": {
                k: {"ok": v.ok, "ver": v.version, **({"err": v.error} if v.error else {})}
                for k, v in self.components.items()
            },
            "disk_free_mb": round(disk.free / (1024 * 1024)),
            "mem_limit_mb": MEM_LIMIT_MB,
            "lowmem": LOWMEM,
            "cpu_limit": CPU_LIMIT,
            "lowcpu": LOWCPU,
            "queue_len": queue_len,
            "last_autosave": self.last_autosave or "never",
        }

    def one_line(self) -> str:
        up = [k for k, v in self.components.items() if v.ok]
        down = [k for k, v in self.components.items() if not v.ok]
        return f"ok:{','.join(up)}" + (f" down:{','.join(down)}" if down else "")


HEALTH = SystemHealth()


def secrets_list() -> list[str]:
    vals = [MCP_TOKEN, GITHUB_PAT, HF_TOKEN]
    return [v for v in vals if v and len(v) >= 6]


def redact(text: str) -> str:
    if not text:
        return text
    out = text
    for sec in secrets_list():
        out = out.replace(sec, "[REDACTED]")
    return out


def scrubbed_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """Minimal subprocess env with all secrets removed."""
    keep = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "USER", "OMP_NUM_THREADS", "BLENDER_USER_EXTENSIONS")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    env.setdefault("HOME", str(HOME_DIR))
    env.setdefault("OMP_NUM_THREADS", "2")
    if extra:
        env.update(extra)
    return env


def load_budgets() -> dict[str, Any]:
    path = WORKSPACE_DIR / "budgets.json"
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            merged = dict(DEFAULT_BUDGETS)
            merged.update(data)
            return merged
        except Exception:
            pass
    return dict(DEFAULT_BUDGETS)


def _probe_cmd(cmd: list[str], timeout: int = 8) -> ComponentStatus:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=scrubbed_env())
        out = (r.stdout or r.stderr or "").strip().splitlines()
        first = out[0][:80] if out else ""
        if r.returncode == 0:
            return ComponentStatus(ok=True, version=first)
        return ComponentStatus(ok=False, error=first or f"exit {r.returncode}")
    except FileNotFoundError:
        return ComponentStatus(ok=False, error="not installed")
    except Exception as exc:
        return ComponentStatus(ok=False, error=str(exc)[:80])


def _probe_vrm() -> ComponentStatus:
    """Enable the VRM add-on in a throwaway Blender. Scans every output line: Blender prints a banner before our marker."""
    expr = (
        "import addon_utils, sys; "
        "mod = None\n"
        "for n in ('bl_ext.blender_org.vrm', 'bl_ext.user_default.vrm', 'io_scene_vrm'):\n"
        "    mod = addon_utils.enable(n, default_set=False, persistent=False)\n"
        "    if mod: break\n"
        "print('vrm_ok' if mod else 'vrm_missing'); sys.exit(0 if mod else 1)"
    )
    try:
        r = subprocess.run(
            [BLENDER_BIN, "-b", "--factory-startup", "--python-expr", expr],
            capture_output=True, text=True, timeout=90, env=scrubbed_env(),
        )
    except subprocess.TimeoutExpired:
        return ComponentStatus(ok=False, error="VRM probe timed out (slow host), not proof it is missing; retry orient(check=true)")
    except Exception as exc:
        return ComponentStatus(ok=False, error=str(exc)[:80])
    lines = [ln.strip() for ln in ((r.stdout or "") + "\n" + (r.stderr or "")).splitlines()]
    if "vrm_ok" in lines:
        return ComponentStatus(ok=True, version="io_scene_vrm enabled")
    return ComponentStatus(ok=False, error="VRM add-on unavailable; check Blender extension install")


def run_self_checks() -> SystemHealth:
    HEALTH.components["git"] = _probe_cmd(["git", "--version"])
    HEALTH.components["rg"] = _probe_cmd([RG_BIN, "--version"])
    HEALTH.components["ffmpeg"] = _probe_cmd([FFMPEG_BIN, "-version"])
    HEALTH.components["node"] = _probe_cmd([NODE_BIN, "--version"])
    HEALTH.components["gltf_transform"] = _probe_cmd([GLTF_TRANSFORM_BIN, "--version"])
    HEALTH.components["toktx"] = _probe_cmd([TOKTX_BIN, "--version"])

    b_stat = _probe_cmd([BLENDER_BIN, "--version"], timeout=30)
    HEALTH.components["blender"] = b_stat
    HEALTH.components["vrm_addon"] = _probe_vrm() if b_stat.ok else ComponentStatus(ok=False, error="blender unavailable")
    return HEALTH


def enforce_cache_lru() -> None:
    """Keep .cache under MAX_CACHE_BYTES by evicting oldest files first."""
    if not CACHE_DIR.exists():
        return
    files: list[tuple[float, int, Path]] = []
    total = 0
    for p in CACHE_DIR.rglob("*"):
        if p.is_file():
            try:
                st = p.stat()
                total += st.st_size
                files.append((st.st_mtime, st.st_size, p))
            except OSError:
                pass
    if total <= MAX_CACHE_BYTES:
        return
    files.sort(key=lambda x: x[0])
    for _, sz, p in files:
        if total <= MAX_CACHE_BYTES:
            break
        try:
            p.unlink(missing_ok=True)
            total -= sz
        except OSError:
            pass
