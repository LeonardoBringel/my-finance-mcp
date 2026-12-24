"""Request id and one log line for every HTTP request."""

import logging
import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from my_finance_mcp.observability.request_id import (
    request_id_var,
    resolve_request_id,
)

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
MAX_PATH_CHARS = 200
# Polled by the container healthcheck, so their successes are kept out of the
# default log level.
HEALTH_PATHS = ("/health", "/ready")


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        started = time.perf_counter()
        request_id = resolve_request_id(
            Headers(scope=scope).get(REQUEST_ID_HEADER)
        )
        # Not reset on the way out: the handler that answers 500 and the
        # error log of uvicorn run after this middleware, in the same task.
        request_id_var.set(request_id)
        status_code = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                message.setdefault("headers", [])
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self._app(scope, receive, send_with_request_id)
        except Exception:
            status_code = 500
            raise
        finally:
            _log_request(scope, status_code, started)


def _log_request(scope: Scope, status_code: int, started: float) -> None:
    path = scope["path"]
    healthy = path in HEALTH_PATHS and 200 <= status_code < 300
    client = scope.get("client")
    logger.log(
        logging.DEBUG if healthy else logging.INFO,
        "http request",
        extra={
            "method": scope["method"],
            "path": path[:MAX_PATH_CHARS],
            "status_code": status_code,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "client_ip": client[0] if client else None,
        },
    )
