"""The single pipeline every tool call goes through."""

import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Generic, TypeVar

from mcp_types import CallToolResult, TextContent

from my_finance_mcp.auth.identity import AuthenticatedUser, current_user
from my_finance_mcp.data.db import SchemaUnreadableError, is_supported_schema
from my_finance_mcp.data.user_data import UserData
from my_finance_mcp.domain.clock import Clock
from my_finance_mcp.domain.errors import ToolInputError
from my_finance_mcp.observability.request_id import request_id_var
from my_finance_mcp.observability.spans import annotate_tool_span
from my_finance_mcp.server.schemas.envelope import (
    D,
    Meta,
    Period,
    ToolResult,
    WarningCode,
)

logger = logging.getLogger(__name__)

A = TypeVar("A")


class CallCache(dict):
    """Per-call cache; a dict subclass so it accepts weak references."""


@dataclass(frozen=True)
class CallContext:
    user_id: int
    today: date
    cache: CallCache
    data: UserData


@dataclass(frozen=True)
class ToolOutput(Generic[D]):
    data: D
    warnings: Sequence[WarningCode] = ()
    period: Period | None = None
    truncated: bool = False


Handler = Callable[[CallContext, A], ToolOutput[D]]


def require_supported_schema(reader: Callable[[], list[str]]) -> None:
    """Refuse the call unless alembic_version holds only known revisions.

    A missing table or grant is refused the same way; a database that does
    not answer propagates, so the client gets the SDK's generic error.
    """
    try:
        supported = is_supported_schema(reader())
    except SchemaUnreadableError:
        supported = False
    if not supported:
        raise ToolInputError(
            "UNSUPPORTED_SCHEMA", "Versão do schema do banco não suportada."
        )


def admit_every_call(user_id: int) -> None:
    return None


class ToolRuntime:
    # schema_check and user_data have no default so a runtime that was not
    # wired fails when it is built, not on the first call.
    def __init__(
        self,
        clock: Clock,
        *,
        schema_check: Callable[[], None],
        user_data: Callable[[int, CallCache], UserData],
        identity: Callable[[], AuthenticatedUser] = current_user,
        rate_limit: Callable[[int], None] = admit_every_call,
    ) -> None:
        self._clock = clock
        self._schema_check = schema_check
        self._user_data = user_data
        self._identity = identity
        self._rate_limit = rate_limit

    def run(
        self,
        name: str,
        args: A,
        handler: Handler[A, D],
        result_type: type[ToolResult[D]],
    ) -> CallToolResult:
        started = time.perf_counter()
        user = None
        status, code = "error", "INTERNAL"
        try:
            user = self._identity()
            # Before the schema check, so refusing a call costs no database
            # read.
            self._rate_limit(user.user_id)
            self._schema_check()
            today = self._clock.today()
            cache = CallCache()
            ctx = CallContext(
                user.user_id, today, cache, self._user_data(user.user_id, cache)
            )
            output = handler(ctx, args)
            meta = Meta(
                period=output.period,
                reference_date=today,
                truncated=output.truncated,
                warnings=list(dict.fromkeys(output.warnings)),
            )
            exclude = {"meta": {"period"}} if output.period is None else None
            structured = result_type(meta=meta, data=output.data).model_dump(
                mode="json", exclude=exclude
            )
            result = CallToolResult(
                content=[
                    TextContent(
                        type="text",
                        text=json.dumps(structured, ensure_ascii=False),
                    )
                ],
                structured_content=structured,
            )
            status, code = "ok", None
            return result
        except ToolInputError as exc:
            code = exc.code
            return CallToolResult(
                content=[TextContent(type="text", text=exc.text)],
                is_error=True,
            )
        finally:
            # The current span is the one the MCP SDK opened for this message.
            annotate_tool_span(
                user.user_id if user else None, request_id_var.get(), code
            )
            logger.info(
                "tool call",
                extra={
                    "tool": name,
                    "status": status,
                    "code": code,
                    "duration_ms": int((time.perf_counter() - started) * 1000),
                    "user_id": user.user_id if user else None,
                    "jti": user.jti if user else None,
                },
            )
