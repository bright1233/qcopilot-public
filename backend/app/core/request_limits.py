"""ASGI request limits that also cover chunked request bodies."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any


class RequestBodyLimitMiddleware:
    """Reject a body after counting received bytes, including chunked bodies.

    Requests with a valid Content-Length are rejected before they reach the
    application.  Chunked requests are buffered up to the configured limit and
    replayed to the downstream ASGI app only after the complete body is known
    to be within the limit.
    """

    def __init__(self, app: Callable[..., Awaitable[Any]], *, max_body_size: int) -> None:
        self.app = app
        self.max_body_size = max(1, int(max_body_size))

    async def __call__(self, scope: dict[str, Any], receive: Callable, send: Callable) -> None:
        if scope.get("type") != "http" or scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return

        headers = {
            key.lower(): value
            for key, value in scope.get("headers", [])
        }
        content_length = headers.get(b"content-length")
        if content_length is not None:
            try:
                if int(content_length) > self.max_body_size:
                    await self._reject(send)
                    return
            except ValueError:
                await self._reject(send)
                return
            await self.app(scope, receive, send)
            return

        messages: list[dict[str, Any]] = []
        total = 0
        while True:
            message = await receive()
            messages.append(message)
            if message.get("type") == "http.request":
                total += len(message.get("body", b""))
                if total > self.max_body_size:
                    await self._reject(send)
                    return
                if not message.get("more_body", False):
                    break
            elif message.get("type") == "http.disconnect":
                break

        index = 0

        async def replay() -> dict[str, Any]:
            nonlocal index
            if index < len(messages):
                value = messages[index]
                index += 1
                return value
            return {"type": "http.disconnect"}

        await self.app(scope, replay, send)

    async def _reject(self, send: Callable) -> None:
        body = json.dumps(
            {
                "error": {
                    "code": 41301,
                    "message": "request body exceeds the configured size limit",
                    "detail": {"max_bytes": self.max_body_size},
                }
            },
            ensure_ascii=False,
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json; charset=utf-8"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


__all__ = ["RequestBodyLimitMiddleware"]
