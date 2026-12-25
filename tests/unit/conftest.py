"""Fixtures shared by the tests: the log and the collector as seen outside."""

import json
import logging
import threading

import pytest
import requests
from mcp.shared import _otel as mcp_otel
from opentelemetry import trace
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from my_finance_mcp.observability import spans


@pytest.fixture
def log_lines(capsys):
    """Reads the JSON lines written to stderr since the last read.

    The root logger starts without the handlers of pytest, so whoever
    configures logging first wins, as in the real process. The app must be
    created inside the test: pytest swaps stderr between fixture setup and
    the test, and the log handler keeps the stream it was created with.
    """
    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    root.handlers.clear()

    def read() -> list[dict]:
        return [
            json.loads(line) for line in capsys.readouterr().err.splitlines()
        ]

    yield read
    root.setLevel(level)
    root.handlers[:] = handlers


class FakeCollector:
    """Answers the requests of the span exporter without opening a socket.

    ``status`` and ``error`` choose the answer, and clearing ``released``
    holds every request until it is set again. ``received`` is set by the
    first request.
    """

    def __init__(self) -> None:
        self.requests: list[requests.PreparedRequest] = []
        self.timeouts: list[float] = []
        self.status = 200
        self.error: Exception | None = None
        self.received = threading.Event()
        self.released = threading.Event()
        self.released.set()

    def send(self, adapter, request, **kwargs) -> requests.Response:
        self.requests.append(request)
        self.timeouts.append(kwargs["timeout"])
        self.received.set()
        assert self.released.wait(10), "the test never released the collector"
        if self.error is not None:
            raise self.error
        response = requests.Response()
        response.status_code = self.status
        response.url = request.url
        response.request = request
        return response

    def resource_spans(self) -> list:
        return [
            resource_spans
            for request in self.requests
            for resource_spans in ExportTraceServiceRequest.FromString(
                request.body
            ).resource_spans
        ]

    def spans(self) -> list:
        return [
            span
            for resource_spans in self.resource_spans()
            for scope_spans in resource_spans.scope_spans
            for span in scope_spans.spans
        ]


def record_spans_with(monkeypatch, provider: TracerProvider) -> None:
    """Sends the spans of the project and of the MCP SDK to provider.

    The global provider can only be set once per process, so the tracers are
    replaced instead.
    """
    monkeypatch.setattr(spans, "_tracer", provider.get_tracer("my_finance_mcp"))
    monkeypatch.setattr(
        mcp_otel, "_tracer", provider.get_tracer("mcp-python-sdk")
    )


@pytest.fixture
def installed_providers(monkeypatch) -> list[TracerProvider]:
    """Providers the app asked to make global, active only in this test."""
    providers = []

    def install(provider: TracerProvider) -> None:
        providers.append(provider)
        record_spans_with(monkeypatch, provider)
        monkeypatch.setattr(trace, "get_tracer_provider", lambda: provider)

    monkeypatch.setattr(trace, "set_tracer_provider", install)
    return providers


@pytest.fixture
def finished_spans(monkeypatch):
    """Records spans in memory and returns the finished ones, oldest first."""
    memory = InMemorySpanExporter()
    provider = TracerProvider(shutdown_on_exit=False)
    provider.add_span_processor(SimpleSpanProcessor(memory))
    record_spans_with(monkeypatch, provider)
    return memory.get_finished_spans


@pytest.fixture
def collector(monkeypatch) -> FakeCollector:
    """Stands in for the network below the real exporter and HTTP session."""
    fake = FakeCollector()

    def send(adapter, request, **kwargs):
        return fake.send(adapter, request, **kwargs)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    return fake
