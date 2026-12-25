"""Spans exported over OTLP/HTTP with a closed list of attributes."""

import importlib.metadata
import json
import logging
import threading
import time

import pytest
import requests
from cryptography.fernet import Fernet
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from opentelemetry.trace import (
    Link,
    NonRecordingSpan,
    SpanContext,
    SpanKind,
    StatusCode,
    TraceFlags,
)
from starlette.testclient import TestClient

from my_finance_mcp import main
from my_finance_mcp.config import Settings
from my_finance_mcp.data.repositories.categories_repository import (
    SELECT_CATEGORIES,
)
from my_finance_mcp.data.repositories.transactions_repository import (
    SELECT_BY_YEARS,
)
from my_finance_mcp.data.user_data import DbUserData
from my_finance_mcp.main import create_app
from my_finance_mcp.observability import tracing
from my_finance_mcp.observability.logs import JsonFormatter
from my_finance_mcp.observability.tracing import (
    AllowlistExporter,
    build_tracer_provider,
)
from tests.unit.db_fakes import FakeEngine
from tests.unit.test_auth_http import TOKEN_VERSION, USER_ID, _post, _token
from tests.unit.test_catalog import (
    B_MARKERS,
    SEPTEMBER,
    FixedClock,
    RecordsData,
)
from tests.unit.test_main import _settings

SECRET = "ZZSECRET-collector-key"
ALLOWED_ATTRIBUTES = {
    "mcp.method.name": "tools/call",
    "mcp.protocol.version": "2025-11-25",
    "jsonrpc.request.id": "7",
    "gen_ai.operation.name": "execute_tool",
    "gen_ai.tool.name": "list_categories",
    "error.type": "tool_error",
    "rpc.response.status_code": "-32602",
    "user.id": "42",
    "app.request_id": "call-1",
    "app.error_code": "INTERNAL",
    "app.table": "categories",
    "app.row_count": 3,
}


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)


def _traced_settings(**overrides) -> Settings:
    return _settings(
        **{
            "TRACING_ENABLED": True,
            "OTEL_EXPORTER_OTLP_ENDPOINT": "http://collector:4318",
            **overrides,
        }
    )


@pytest.fixture
def build(collector):
    """Builds providers over the fake collector and shuts them down."""
    providers = []

    def build(**overrides) -> TracerProvider:
        provider = build_tracer_provider(_traced_settings(**overrides))
        providers.append(provider)
        return provider

    yield build
    collector.status, collector.error = 200, None
    for provider in providers:
        provider.shutdown()


def _finish_span(provider: TracerProvider, name: str = "sample") -> None:
    provider.get_tracer("test").start_span(name).end()


def test_exported_span_keeps_only_the_allowed_content():
    memory = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(AllowlistExporter(memory)))
    tracer = provider.get_tracer("test")
    parent = tracer.start_span("parent")
    span = tracer.start_span(
        "tools/call list_categories",
        context=trace.set_span_in_context(parent),
        kind=SpanKind.SERVER,
        attributes={**ALLOWED_ATTRIBUTES, "db.statement": "ZZSQL"},
        links=[Link(parent.get_span_context(), {"note": "ZZLINK"})],
    )
    span.record_exception(ValueError("ZZEVENT"))
    span.set_status(StatusCode.ERROR, "ZZSTATUS")
    span.end()

    [exported] = memory.get_finished_spans()
    assert dict(exported.attributes) == ALLOWED_ATTRIBUTES
    assert exported.events == ()
    assert exported.links == ()
    assert exported.status.status_code is StatusCode.ERROR
    assert exported.status.description is None
    assert exported.name == "tools/call list_categories"
    assert exported.context == span.context
    assert exported.parent == parent.get_span_context()
    assert exported.kind is SpanKind.SERVER
    assert (exported.start_time, exported.end_time) == (
        span.start_time,
        span.end_time,
    )
    assert exported.resource == span.resource
    assert exported.instrumentation_scope == span.instrumentation_scope


def test_no_other_attribute_is_allowed():
    assert tracing.ALLOWED_ATTRIBUTES == set(ALLOWED_ATTRIBUTES)


class RecordingExporter(SpanExporter):
    def __init__(self) -> None:
        self.closed = 0

    def export(self, spans):
        return SpanExportResult.FAILURE

    def shutdown(self):
        self.closed += 1


def test_allowlist_exporter_forwards_the_result_and_the_shutdown():
    inner = RecordingExporter()
    exporter = AllowlistExporter(inner)

    assert exporter.export([]) is SpanExportResult.FAILURE
    exporter.shutdown()

    assert inner.closed == 1


def test_tracing_off_builds_nothing(monkeypatch, collector):
    def refuse(*args, **kwargs):
        raise AssertionError("an exporter was created")

    monkeypatch.setattr(tracing, "OTLPSpanExporter", refuse)
    before = threading.enumerate()

    provider = build_tracer_provider(
        _settings(
            OTEL_EXPORTER_OTLP_ENDPOINT="http://collector:4318",
            OTEL_EXPORTER_OTLP_HEADERS="x-key=1",
        )
    )

    assert provider is None
    assert threading.enumerate() == before
    assert collector.requests == []


@pytest.mark.parametrize(
    "endpoint", ["http://collector:4318/otel", "http://collector:4318/otel/"]
)
def test_spans_are_posted_with_the_headers_and_the_service(
    build, collector, endpoint
):
    provider = build(
        OTEL_EXPORTER_OTLP_ENDPOINT=endpoint,
        OTEL_EXPORTER_OTLP_HEADERS=f"Authorization=Bearer%20{SECRET},x-v=4",
    )
    _finish_span(provider)

    provider.force_flush()

    [request] = collector.requests
    assert request.method == "POST"
    assert request.url == "http://collector:4318/otel/v1/traces"
    assert request.headers["Authorization"] == f"Bearer {SECRET}"
    assert request.headers["x-v"] == "4"
    assert request.headers["Content-Type"] == "application/x-protobuf"
    [resource_spans] = collector.resource_spans()
    assert {
        attribute.key: attribute.value.string_value
        for attribute in resource_spans.resource.attributes
    } == {
        "service.name": "my-finance-mcp",
        "service.version": importlib.metadata.version("my-finance-mcp"),
    }
    assert [span.name for span in collector.spans()] == ["sample"]


def test_exported_spans_go_through_the_allowlist(build, collector):
    provider = build()
    span = provider.get_tracer("test").start_span("sample")
    span.set_attributes({"app.table": "categories", "db.statement": "ZZSQL"})
    span.record_exception(ValueError("ZZEVENT"))
    span.end()

    provider.force_flush()

    [exported] = collector.spans()
    assert [attribute.key for attribute in exported.attributes] == ["app.table"]
    assert b"ZZ" not in collector.requests[0].body


def test_span_of_an_unsampled_remote_parent_is_exported(build, collector):
    remote = SpanContext(
        trace_id=0x1234,
        span_id=0x5678,
        is_remote=True,
        trace_flags=TraceFlags(TraceFlags.DEFAULT),
    )
    provider = build()
    context = trace.set_span_in_context(NonRecordingSpan(remote))
    provider.get_tracer("test").start_span("sample", context=context).end()

    provider.force_flush()

    [span] = collector.spans()
    assert int.from_bytes(span.trace_id) == 0x1234
    assert int.from_bytes(span.parent_span_id) == 0x5678


def _logged(caplog) -> str:
    return "\n".join(
        [caplog.text]
        + [JsonFormatter().format(record) for record in caplog.records]
    )


@pytest.mark.parametrize(
    "failure",
    [
        {"status": 503},
        {"error": requests.exceptions.ConnectionError("connection refused")},
    ],
    ids=["unavailable", "unreachable"],
)
def test_failed_export_gives_up_within_five_seconds(
    build, collector, caplog, failure
):
    caplog.set_level(logging.DEBUG)
    provider = build(
        OTEL_EXPORTER_OTLP_HEADERS=f"Authorization=Bearer {SECRET}"
    )
    for name, value in failure.items():
        setattr(collector, name, value)
    _finish_span(provider)

    started = time.monotonic()
    provider.force_flush()
    elapsed = time.monotonic() - started

    assert elapsed <= 5
    assert len(collector.requests) > 1
    # An attempt that gets no answer is bounded too.
    assert all(0 < timeout <= 5 for timeout in collector.timeouts)
    assert "Failed to export" in caplog.text
    assert SECRET not in _logged(caplog)

    # The spans of the failed export were dropped, not kept for later.
    attempts = len(collector.requests)
    collector.status, collector.error = 200, None
    provider.force_flush()
    assert len(collector.requests) == attempts


@pytest.fixture
def served_app(monkeypatch):
    """Everything the real app needs to answer a tool call but the data."""
    monkeypatch.setattr(main, "SystemClock", FixedClock)
    monkeypatch.setattr(main, "read_schema_revisions", lambda engine: ["0009"])
    monkeypatch.setattr(main, "get_token_version", lambda *args: TOKEN_VERSION)


def _call(client, name, arguments):
    response = _post(
        client,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        },
        Authorization=f"Bearer {_token()}",
    )
    assert response.status_code == 200
    return response.json()


def test_tool_spans_reach_the_collector_without_user_data(
    served_app, installed_providers, collector, monkeypatch
):
    settings = _traced_settings(OTEL_EXPORTER_OTLP_HEADERS=f"x-key={SECRET}")
    fernet = Fernet(settings.FERNET_KEY.get_secret_value())

    def enc(text: str) -> str:
        return fernet.encrypt(text.encode()).decode()

    category = (3, enc("ZZCATB"), enc("saida"))
    when, value, description = "2026-09-10", "987654.32", "ZZDESCB"
    engine = FakeEngine(
        {
            SELECT_CATEGORIES: [category],
            SELECT_BY_YEARS: [
                (1, 2026, enc(when), enc(value), enc(description), *category)
                + (None, None, None)
            ],
        }
    )
    monkeypatch.setattr(
        main,
        "DbUserData",
        lambda _, key, user_id, cache: DbUserData(engine, key, user_id, cache),
    )
    search = {**SEPTEMBER, "text": "zzdescb", "categories": ["zzcatb"]}

    with TestClient(create_app(settings)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 200
        answer = _call(client, "search_transactions", search)

    # The marked row matched the marked arguments.
    assert all(marker in json.dumps(answer) for marker in B_MARKERS)
    assert {
        (request.method, request.url) for request in collector.requests
    } == {("POST", "http://collector:4318/v1/traces")}
    for request in collector.requests:
        assert request.headers["x-key"] == SECRET
        body = request.body.lower()
        for marker in (*B_MARKERS, when, "select"):
            assert marker.lower().encode() not in body

    exported = collector.spans()
    [tool] = [span for span in exported if not span.parent_span_id]
    assert tool.name == "tools/call search_transactions"
    children = [span for span in exported if span is not tool]
    assert {span.name for span in children} == {"db.query", "decrypt"}
    assert {span.parent_span_id for span in children} == {tool.span_id}
    assert {
        attribute.key for span in exported for attribute in span.attributes
    } <= set(ALLOWED_ATTRIBUTES)


@pytest.mark.parametrize("failure", ["unreachable", "blocked"])
def test_failing_collector_does_not_change_or_delay_the_answer(
    served_app, installed_providers, collector, monkeypatch, failure
):
    monkeypatch.setattr(main, "DbUserData", lambda *args: RecordsData(USER_ID))
    # Exports right after the first call instead of within five seconds.
    monkeypatch.setenv("OTEL_BSP_SCHEDULE_DELAY", "10")
    with TestClient(create_app(_settings())) as client:
        expected = _call(client, "list_categories", {})
    if failure == "unreachable":
        collector.error = requests.exceptions.ConnectionError("refused")
    else:
        collector.released.clear()

    with TestClient(create_app(_traced_settings())) as client:
        try:
            first = _call(client, "list_categories", {})
            assert collector.received.wait(5)
            second = _call(client, "list_categories", {})
            # Nothing was delivered yet: the export of the first call is
            # still waiting for the collector, or for its next attempt.
            sent_spans = {span.span_id for span in collector.spans()}
        finally:
            collector.error = None
            collector.released.set()

    assert expected["result"]["isError"] is False
    assert first == expected
    assert second == expected
    # The spans of the second call were only sent afterwards.
    assert {span.span_id for span in collector.spans()} > sent_spans


def test_headers_read_from_the_environment_are_not_logged(
    build, collector, caplog, monkeypatch
):
    # The exporter parses the same variable by itself and logs the items it
    # refuses; quotes and semicolons are valid in a header but not to it.
    raw = f'x-key="{SECRET};v1"'
    parser_logger = logging.getLogger("opentelemetry.util.re")
    monkeypatch.setattr(parser_logger, "disabled", False)
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_HEADERS", raw)
    caplog.set_level(logging.DEBUG)

    provider = build(OTEL_EXPORTER_OTLP_HEADERS=raw)
    _finish_span(provider)
    provider.force_flush()

    [request] = collector.requests
    assert request.headers["x-key"] == f'"{SECRET};v1"'
    assert SECRET not in _logged(caplog)
