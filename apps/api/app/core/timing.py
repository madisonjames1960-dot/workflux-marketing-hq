"""One short log line per API request: method, path, status and how long it took.

Shows which screens are slow in the server log. Long random parts of a path (form links,
unsubscribe links, webhook tokens) are hidden, and nothing about the caller is logged.
"""

from __future__ import annotations

import logging
import re
import time

log = logging.getLogger("uvicorn.error")

_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
SLOW_MS = 1000


def safe_path(path: str) -> str:
    parts = []
    for part in path.split("/"):
        if len(part) >= 20 and not _UUID.match(part):
            parts.append("…")
        else:
            parts.append(part)
    return "/".join(parts)


class RequestTimingMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            ms = (time.perf_counter() - started) * 1000
            log.info(
                "request %s %s %s %.0fms%s",
                scope.get("method", "?"),
                safe_path(scope.get("path", "")),
                status["code"],
                ms,
                " SLOW" if ms >= SLOW_MS else "",
            )
