"""Async background job queue with single-Blender concurrency, persistence, and restart recovery."""
from __future__ import annotations

import asyncio
import json
import secrets
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from .config import JOBS_DIR, redact

JobFunc = Callable[[dict[str, Any], Callable[[float, str], None]], Awaitable[dict[str, Any]]]


@dataclass
class JobRecord:
    id: str
    kind: str
    state: str = "queued"  # queued | running | done | error | cancelled | lost
    progress: float = 0.0
    note: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    eta_s: float | None = None
    result: dict[str, Any] | None = None
    error: str = ""

    def save(self) -> None:
        JOBS_DIR.mkdir(parents=True, exist_ok=True)
        path = JOBS_DIR / f"{self.id}.json"
        path.write_text(json.dumps(asdict(self), separators=(",", ":")), encoding="utf-8")

    def summary(self, queue_pos: int | None = None) -> dict[str, Any]:
        d: dict[str, Any] = {
            "id": self.id,
            "kind": self.kind,
            "state": self.state,
            "pct": round(self.progress * 100, 1),
        }
        if self.note:
            d["note"] = self.note[:120]
        if queue_pos is not None:
            d["qpos"] = queue_pos
        if self.eta_s is not None and self.state == "running":
            d["eta_s"] = round(self.eta_s, 1)
        if self.error:
            d["err"] = redact(self.error)[:200]
        return d


class JobManager:
    """Runs at most 1 Blender job at a time; non-Blender jobs can run concurrently."""

    def __init__(self) -> None:
        self.records: dict[str, JobRecord] = {}
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._blender_lock = asyncio.Lock()
        self._blender_queue: list[str] = []

    def recover_on_boot(self) -> int:
        JOBS_DIR.mkdir(parents=True, exist_ok=True)
        lost = 0
        for p in sorted(JOBS_DIR.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                rec = JobRecord(**data)
                if rec.state in ("queued", "running"):
                    rec.state = "lost"
                    rec.error = "server restarted while job was active"
                    rec.finished_at = time.time()
                    rec.save()
                    lost += 1
                self.records[rec.id] = rec
            except Exception:
                pass
        return lost

    def _evict(self, keep: int = 60) -> None:
        done = [r for r in self.records.values() if r.state in ("done", "error", "cancelled", "lost")]
        if len(done) <= keep:
            return
        done.sort(key=lambda r: r.finished_at or r.created_at)
        for r in done[: len(done) - keep]:
            self.records.pop(r.id, None)
            self._tasks.pop(r.id, None)
            (JOBS_DIR / f"{r.id}.json").unlink(missing_ok=True)

    def queue_length(self) -> int:
        return sum(1 for r in self.records.values() if r.state in ("queued", "running"))

    def submit(
        self,
        kind: str,
        fn: JobFunc,
        params: dict[str, Any],
        uses_blender: bool = True,
    ) -> JobRecord:
        self._evict()
        jid = f"{kind[:4]}_{secrets.token_hex(4)}"
        rec = JobRecord(id=jid, kind=kind, state="queued", note="queued")
        self.records[jid] = rec
        rec.save()
        if uses_blender:
            self._blender_queue.append(jid)

        async def _runner() -> None:
            def _progress(pct: float, note: str = "", eta_s: float | None = None) -> None:
                rec.progress = max(0.0, min(1.0, pct))
                if note:
                    rec.note = note
                if eta_s is not None:
                    rec.eta_s = eta_s
                rec.save()

            try:
                if uses_blender:
                    async with self._blender_lock:
                        if jid in self._blender_queue:
                            self._blender_queue.remove(jid)
                        rec.state = "running"
                        rec.started_at = time.time()
                        rec.note = "running"
                        rec.save()
                        res = await fn(params, _progress)
                else:
                    rec.state = "running"
                    rec.started_at = time.time()
                    rec.note = "running"
                    rec.save()
                    res = await fn(params, _progress)
                rec.result = res
                rec.progress = 1.0
                rec.state = "done"
                rec.finished_at = time.time()
                rec.note = "done"
                rec.save()
            except asyncio.CancelledError:
                rec.state = "cancelled"
                rec.finished_at = time.time()
                rec.note = "cancelled"
                rec.save()
            except Exception as exc:
                rec.state = "error"
                rec.error = redact(str(exc))
                rec.finished_at = time.time()
                rec.note = "failed"
                rec.save()
            finally:
                if jid in self._blender_queue:
                    self._blender_queue.remove(jid)

        self._tasks[jid] = asyncio.create_task(_runner())
        return rec

    def get(self, jid: str) -> JobRecord | None:
        return self.records.get(jid)

    def queue_pos(self, jid: str) -> int | None:
        if jid in self._blender_queue:
            return self._blender_queue.index(jid) + 1
        return None

    def cancel(self, jid: str) -> bool:
        task = self._tasks.get(jid)
        rec = self.records.get(jid)
        if not rec or rec.state not in ("queued", "running"):
            return False
        if task and not task.done():
            task.cancel()
        rec.state = "cancelled"
        rec.finished_at = time.time()
        rec.save()
        return True

    def list_recent(self, limit: int = 15) -> list[dict[str, Any]]:
        ordered = sorted(self.records.values(), key=lambda r: r.created_at, reverse=True)[:limit]
        return [r.summary(self.queue_pos(r.id)) for r in ordered]


JOBS = JobManager()
