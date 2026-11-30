"""Thin ASGI prefix-stripping token auth middleware with constant-time check, rate limit, and /mcp normalization."""
from __future__ import annotations

import hmac
import time
from collections import defaultdict, deque
from typing import Any, Awaitable, Callable

ASGIApp = Callable[[dict[str, Any], Callable[..., Awaitable[Any]], Callable[..., Awaitable[Any]]], Awaitable[None]]


class PathTokenMiddleware:
    """
    Validates /<MCP_TOKEN>/... in constant time, strips the prefix from scope['path'],
    normalizes /mcp/ -> /mcp, allows public /health and /dl/<tok>, enforces failure rate-limit,
    and ensures default Accept header for /mcp Streamable HTTP clients.
    """

    def __init__(self, app: ASGIApp, token: str, max_failures_per_min: int = 30) -> None:
        self.app = app
        self.token = token
        self.max_failures = max_failures_per_min
        self._failures: dict[str, deque[float]] = defaultdict(deque)

    def _client_ip(self, scope: dict[str, Any]) -> str:
        for k, v in scope.get("headers") or []:
            if k.lower() == b"x-forwarded-for":
                return v.decode("latin-1", "ignore").split(",")[0].strip()
        client = scope.get("client")
        return client[0] if client else "unknown"

    def _is_rate_limited(self, ip: str) -> bool:
        now = time.monotonic()
        dq = self._failures[ip]
        while dq and now - dq[0] > 60.0:
            dq.popleft()
        return len(dq) >= self.max_failures

    def _record_failure(self, ip: str) -> None:
        self._failures[ip].append(time.monotonic())
        if len(self._failures) > 5000:
            self._failures.clear()

    async def _send_bare(self, send: Callable[..., Awaitable[Any]], status: int) -> None:
        await send({
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-length", b"0")],
        })
        await send({"type": "http.response.body", "body": b""})

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        kind = scope["type"]
        if kind == "lifespan":
            await self.app(scope, receive, send)
            return
        if kind == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        if kind != "http":
            return

        path: str = scope.get("path", "") or "/"
        if path == "/health" or path.startswith("/dl/"):
            await self.app(scope, receive, send)
            return

        ip = self._client_ip(scope)
        if self._is_rate_limited(ip):
            await self._send_bare(send, 429)
            return
        if not self.token:
            await self._send_bare(send, 404)
            return

        parts = path.lstrip("/").split("/", 1)
        supplied = parts[0] if parts else ""
        if not supplied or not hmac.compare_digest(supplied.encode("utf-8"), self.token.encode("utf-8")):
            self._record_failure(ip)
            await self._send_bare(send, 404)
            return

        rest = "/" + parts[1] if len(parts) > 1 and parts[1] else "/"
        if rest == "/mcp/":
            rest = "/mcp"
        elif rest == "/health":
            rest = "/_auth_health"

        new_scope = dict(scope)
        new_scope["path"] = rest
        new_scope["raw_path"] = rest.encode("utf-8")
        new_scope["root_path"] = ""

        if rest == "/mcp" or rest.startswith("/mcp/"):
            headers = list(scope.get("headers") or [])
            if not any(k.lower() == b"accept" for k, _ in headers):
                headers.append((b"accept", b"application/json, text/event-stream"))
                new_scope["headers"] = headers

        await self.app(new_scope, receive, send)
