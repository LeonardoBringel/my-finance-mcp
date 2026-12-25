"""Fixtures shared by the tests: the log and the collector as seen outside."""

import json
import logging
import threading

import pytest
import requests
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)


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
    holds every request until it is set again.
    """

    def __init__(self) -> None:
        self.requests: list[requests.PreparedRequest] = []
        self.timeouts: list[float] = []
        self.status = 200
        self.error: Exception | None = None
        self.released = threading.Event()
        self.released.set()

    def send(self, adapter, request, **kwargs) -> requests.Response:
        self.requests.append(request)
        self.timeouts.append(kwargs["timeout"])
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


@pytest.fixture
def collector(monkeypatch) -> FakeCollector:
    """Stands in for the network below the real exporter and HTTP session."""
    fake = FakeCollector()

    def send(adapter, request, **kwargs):
        return fake.send(adapter, request, **kwargs)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", send)
    return fake
