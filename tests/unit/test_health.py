"""Liveness (/health) and readiness (/ready)."""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from my_finance_mcp.api.errors import register_error_handlers
from my_finance_mcp.api.routes.health import get_revision_reader, routes
from my_finance_mcp.data import db
from my_finance_mcp.data.db import (
    DatabaseUnavailableError,
    SchemaUnreadableError,
)

HEALTH_LOGGER = "my_finance_mcp.api.routes.health"

DB_UNAVAILABLE_BODY = {
    "error": {
        "code": "DB_UNAVAILABLE",
        "message": "Banco de dados indisponível.",
    }
}
UNSUPPORTED_SCHEMA_BODY = {
    "error": {
        "code": "UNSUPPORTED_SCHEMA",
        "message": "Versão do schema do banco não suportada.",
    }
}


def _client_with_reader(reader) -> TestClient:
    app = Starlette(routes=routes)
    register_error_handlers(app)
    app.state.revision_reader = reader
    return TestClient(app, raise_server_exceptions=False)


def _returning(revisions):
    return lambda: list(revisions)


def _raising(error: Exception):
    def reader():
        raise error

    return reader


def _warnings(caplog) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == HEALTH_LOGGER and record.levelno == logging.WARNING
    ]


def test_health_is_ok_without_touching_the_reader():
    calls = []

    def reader_must_not_run():
        calls.append("reader")
        raise AssertionError("/health called the revision reader")

    client = _client_with_reader(reader_must_not_run)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert calls == []


@pytest.mark.parametrize("revisions", [["0009"], ["0009", "0009"]])
def test_ready_with_supported_revisions(revisions):
    client = _client_with_reader(_returning(revisions))

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "schema_revisions": ["0009"]}


def test_ready_lists_distinct_revisions_in_order(monkeypatch):
    # A single supported revision cannot show ordering, so widen the set.
    monkeypatch.setattr(db, "SUPPORTED_SCHEMA_REVISIONS", ("0008", "0009"))
    client = _client_with_reader(_returning(["0009", "0008", "0009"]))

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "schema_revisions": ["0008", "0009"],
    }


def test_ready_when_database_is_unavailable():
    client = _client_with_reader(_raising(DatabaseUnavailableError()))

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == DB_UNAVAILABLE_BODY


@pytest.mark.parametrize("revisions", [[], ["0009", "0010"]])
def test_ready_with_unsupported_revisions_logs_them(revisions, caplog):
    client = _client_with_reader(_returning(revisions))

    with caplog.at_level(logging.WARNING, logger=HEALTH_LOGGER):
        response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == UNSUPPORTED_SCHEMA_BODY
    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert repr(revisions) in warnings[0]


def test_ready_when_schema_is_unreadable():
    error = SchemaUnreadableError("permission denied for alembic_version")
    client = _client_with_reader(_raising(error))

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.json() == UNSUPPORTED_SCHEMA_BODY


def test_get_revision_reader_returns_the_app_reader():
    sentinel = object()
    request = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(revision_reader=sentinel))
    )

    assert get_revision_reader(request) is sentinel


@pytest.mark.parametrize(
    ("path", "reader", "status"),
    [
        ("/health", _returning(["0009"]), 200),
        ("/ready", _returning(["0009"]), 200),
        ("/ready", _raising(DatabaseUnavailableError()), 503),
        ("/ready", _returning([]), 503),
    ],
)
def test_head_has_the_status_of_get_without_a_body(path, reader, status):
    client = _client_with_reader(reader)

    response = client.head(path)

    assert response.status_code == status
    assert client.get(path).status_code == status
    assert response.content == b""


def test_health_answers_while_ready_waits_for_the_database():
    reading, release = threading.Event(), threading.Event()

    def slow_reader():
        reading.set()
        release.wait(10)
        return ["0009"]

    # Entering the client keeps both requests on the same event loop.
    with (
        _client_with_reader(slow_reader) as client,
        ThreadPoolExecutor() as pool,
    ):
        try:
            ready = pool.submit(client.get, "/ready")
            assert reading.wait(5)
            health = pool.submit(client.get, "/health").result(timeout=5)
            assert not ready.done()
        finally:
            release.set()

        assert health.status_code == 200
        assert ready.result(timeout=5).status_code == 200


def test_routes_answer_without_authorization():
    client = _client_with_reader(_returning(["0009"]))

    health_response = client.get("/health")
    ready_response = client.get("/ready")

    assert "authorization" not in health_response.request.headers
    assert "authorization" not in ready_response.request.headers
    assert health_response.status_code == 200
    assert ready_response.status_code == 200
