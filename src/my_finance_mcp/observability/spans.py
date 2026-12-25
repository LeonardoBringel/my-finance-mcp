"""Spans of the server's own work; without an exporter they cost nothing."""

from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace
from opentelemetry.trace import Span, StatusCode

_tracer = trace.get_tracer("my_finance_mcp")


@contextmanager
def internal_span(name: str, table: str) -> Iterator[Span]:
    """Child of the current span, marked as failed when the block raises."""
    with _tracer.start_as_current_span(
        name,
        attributes={"app.table": table},
        record_exception=False,
        set_status_on_exception=False,
    ) as span:
        try:
            yield span
        except Exception:
            # No description: the text of the exception may quote user data.
            span.set_status(StatusCode.ERROR)
            raise


def set_row_count(span: Span, count: int) -> None:
    span.set_attribute("app.row_count", count)


def annotate_tool_span(
    user_id: int | None, request_id: str | None, error_code: str | None
) -> None:
    """Identify the caller and the outcome on the span of the current call."""
    attributes = {
        "user.id": None if user_id is None else str(user_id),
        "app.request_id": request_id,
        "app.error_code": error_code,
    }
    trace.get_current_span().set_attributes(
        {name: value for name, value in attributes.items() if value is not None}
    )
