"""Path confinement, alias resolution, compact JSON/error formatting, and expiring download links."""
from __future__ import annotations

import json
import secrets
import time
from pathlib import Path
from typing import Any

from .config import DEFAULT_MAX_CHARS, PINS_FILE, WORKSPACE_DIR, redact

# In-memory expiring single-file download tokens: token -> (rel_path, expires_ts)
_DOWNLOAD_LINKS: dict[str, tuple[str, float]] = {}


def compact_json(data: Any, max_chars: int = DEFAULT_MAX_CHARS, next_hint: str = "") -> str:
    raw = json.dumps(data, separators=(",", ":"), ensure_ascii=False, default=str)
    raw = redact(raw)
    if len(raw) <= max_chars:
        return raw
    cut = raw[: max(200, max_chars - 160)]
    payload = {"truncated": True, "len": len(raw), "head": cut}
    if next_hint:
        payload["next"] = next_hint
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def cap_text(text: str, max_chars: int = DEFAULT_MAX_CHARS, next_hint: str = "") -> str:
    clean = redact(text)
    if len(clean) <= max_chars:
        return clean
    tail = f"\n[truncated:true len={len(clean)}" + (f" next={next_hint}]" if next_hint else "]")
    return clean[: max(200, max_chars - len(tail))] + tail


def err_json(code: str, msg: str, fix: str = "") -> str:
    payload: dict[str, Any] = {"ok": False, "err": code, "msg": redact(msg)[:300]}
    if fix:
        payload["fix"] = redact(fix)[:200]
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def format_last_traceback(tb_text: str) -> str:
    """Return only the final frame + error line from a Python/Blender traceback."""
    lines = [ln.rstrip() for ln in redact(tb_text).splitlines() if ln.strip()]
    if not lines:
        return "unknown error"
    last_err = lines[-1]
    file_line = ""
    src_line = ""
    for i in range(len(lines) - 2, -1, -1):
        if lines[i].lstrip().startswith('File "'):
            file_line = lines[i].strip()
            if i + 1 < len(lines) - 1:
                src_line = lines[i + 1].strip()
            break
    parts = [p for p in (file_line, src_line, last_err) if p]
    return " | ".join(parts)[:300]


def load_pins() -> dict[str, str]:
    if not PINS_FILE.exists():
        return {}
    try:
        data = json.loads(PINS_FILE.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_pins(pins: dict[str, str]) -> None:
    PINS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PINS_FILE.write_text(json.dumps(pins, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def resolve_alias(path_or_alias: str) -> str:
    s = path_or_alias.strip()
    if not s:
        return s
    pins = load_pins()
    key = s[1:] if s.startswith("@") else s
    if key in pins:
        return pins[key]
    return s


def safe_path(rel_or_alias: str, allow_missing: bool = True) -> Path:
    """Resolve path inside WORKSPACE_DIR; reject escapes, absolute paths, and symlink breakouts."""
    raw = resolve_alias(rel_or_alias)
    if not raw or raw in (".", "./"):
        return WORKSPACE_DIR
    if raw.startswith("/") or raw.startswith("\\") or ".." in Path(raw).parts:
        raise ValueError(f"path escapes workspace: {rel_or_alias}")
    candidate = (WORKSPACE_DIR / raw).resolve()
    ws_resolved = WORKSPACE_DIR.resolve()
    if candidate != ws_resolved and ws_resolved not in candidate.parents:
        raise ValueError(f"symlink or path escapes workspace: {rel_or_alias}")
    if not allow_missing and not candidate.exists():
        raise FileNotFoundError(f"not found: {raw}")
    return candidate


def rel_str(path: Path) -> str:
    try:
        return path.resolve().relative_to(WORKSPACE_DIR.resolve()).as_posix()
    except Exception:
        return path.name


def create_download_link(rel_path: str, ttl_s: int = 3600) -> tuple[str, int]:
    now = time.time()
    expired = [k for k, (_, exp) in _DOWNLOAD_LINKS.items() if exp < now]
    for k in expired:
        _DOWNLOAD_LINKS.pop(k, None)
    token = secrets.token_urlsafe(24)
    _DOWNLOAD_LINKS[token] = (rel_path, now + ttl_s)
    return token, ttl_s


def consume_download_link(token: str) -> str | None:
    item = _DOWNLOAD_LINKS.get(token)
    if not item:
        return None
    rel_path, exp = item
    if time.time() > exp:
        _DOWNLOAD_LINKS.pop(token, None)
        return None
    return rel_path


def make_test_png_bytes() -> bytes:
    """Create a tiny 64x64 test PNG for orient(check=true)."""
    from io import BytesIO
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (64, 64), (16, 24, 38))
    draw = ImageDraw.Draw(img)
    draw.rectangle([4, 4, 59, 59], outline=(56, 189, 248), width=2)
    draw.line([12, 32, 52, 32], fill=(251, 146, 60), width=3)
    draw.ellipse([22, 22, 42, 42], outline=(248, 250, 252), width=2)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
