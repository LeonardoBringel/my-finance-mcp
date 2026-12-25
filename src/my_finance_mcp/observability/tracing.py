"""Export of the spans to an OTLP/HTTP collector, without user data."""

import importlib.metadata
import logging
from collections.abc import Sequence

from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
    OTLPSpanExporter,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.sdk.trace.sampling import ALWAYS_ON
from opentelemetry.trace import Status

from my_finance_mcp.config import Settings, parse_otlp_headers

SERVICE_NAME = "my-finance-mcp"
EXPORT_TIMEOUT_SECONDS = 5

ALLOWED_ATTRIBUTES = frozenset(
    {
        "mcp.method.name",
        "mcp.protocol.version",
        "jsonrpc.request.id",
        "gen_ai.operation.name",
        "gen_ai.tool.name",
        "error.type",
        "rpc.response.status_code",
        "user.id",
        "app.request_id",
        "app.error_code",
        "app.table",
        "app.row_count",
    }
)


class AllowlistExporter(SpanExporter):
    """Rebuilds each span with only the content that may leave the server.

    The MCP SDK writes the text of an exception to events and to the status
    description, and that text may quote user data.
    """

    def __init__(self, inner: SpanExporter) -> None:
        self._inner = inner

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self._inner.export([_allowed(span) for span in spans])

    def shutdown(self) -> None:
        self._inner.shutdown()


def _allowed(span: ReadableSpan) -> ReadableSpan:
    return ReadableSpan(
        name=span.name,
        context=span.context,
        parent=span.parent,
        resource=span.resource,
        attributes={
            name: value
            for name, value in span.attributes.items()
            if name in ALLOWED_ATTRIBUTES
        },
        kind=span.kind,
        status=Status(span.status.status_code),
        start_time=span.start_time,
        end_time=span.end_time,
        instrumentation_scope=span.instrumentation_scope,
    )


def build_tracer_provider(settings: Settings) -> TracerProvider | None:
    """Provider that exports every span in the background, or None when off."""
    if not settings.TRACING_ENABLED:
        return None
    # The exporter also parses OTEL_EXPORTER_OTLP_HEADERS from the environment
    # and logs, value included, each item it refuses. This logger has no other
    # use, and the headers passed below were validated with the settings.
    logging.getLogger("opentelemetry.util.re").disabled = True
    headers = settings.OTEL_EXPORTER_OTLP_HEADERS
    exporter = OTLPSpanExporter(
        endpoint=f"{settings.OTEL_EXPORTER_OTLP_ENDPOINT.rstrip('/')}/v1/traces",
        headers=parse_otlp_headers(
            headers.get_secret_value() if headers else ""
        ),
        timeout=EXPORT_TIMEOUT_SECONDS,
    )
    provider = TracerProvider(
        sampler=ALWAYS_ON,
        resource=Resource(
            {
                "service.name": SERVICE_NAME,
                "service.version": importlib.metadata.version(SERVICE_NAME),
            }
        ),
    )
    provider.add_span_processor(BatchSpanProcessor(AllowlistExporter(exporter)))
    return provider
