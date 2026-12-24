"""Logs which MCP client is connecting."""

import logging
from collections.abc import Mapping
from typing import Any

from mcp.server.context import CallNext, HandlerResult, ServerRequestContext

logger = logging.getLogger(__name__)

MAX_CHARS = 64


async def log_client_info(
    ctx: ServerRequestContext[Any, Any], call_next: CallNext
) -> HandlerResult:
    """MCP middleware that only observes `initialize`.

    It runs before the SDK validates the message, so clientInfo may be
    missing or have any type; an unusable field is left out.
    """
    if ctx.method == "initialize":
        info = (ctx.params or {}).get("clientInfo")
        if isinstance(info, Mapping):
            fields = {
                f"client_{key}": info[key][:MAX_CHARS]
                for key in ("name", "version")
                if isinstance(info.get(key), str)
            }
            if fields:
                logger.info("mcp client", extra=fields)
    return await call_next(ctx)
