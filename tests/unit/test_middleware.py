"""Request id and log line of every HTTP request, over create_app."""

import json
import logging
import uuid
from contextlib import contextmanager

import pytest
from starlette.testclient import TestClient

from my_finance_mcp import main
from my_finance_mcp.api.middleware import RequestContextMiddleware
from my_finance_mcp.config import Settings
from my_finance_mcp.data.db import DatabaseUnavailableError
from my_finance_mcp.main import create_app
from tests.unit.test_auth_http import TOKEN_VERSION, _post, _token
from tests.unit.test_main import _settings

MARKER = "ZZSECRET-lookup-bug"


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def readable_database(monkeypatch):
    monkeypatch.setattr(main, "read_schema_revisions", lambda engine: ["0009"])
    monkeypatch.setattr(main, "get_token_version", lambda *args: TOKEN_VERSION)


@contextmanager
def running_client():
    """Client over the app in DEBUG, where every request line is written."""
    app = create_app(_settings(LOG_LEVEL="DEBUG"))
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def http_lines(lines) -> list[dict]:
    return [line for line in lines if line["message"] == "http request"]


def bearer() -> dict[str, str]:
    return {"Authorization": f"Bearer {_token()}"}


@pytest.mark.parametrize(
    ("send", "status"),
    [
        pytest.param(lambda c, h: c.get("/health", headers=h), 200, id="ok"),
        pytest.param(lambda c, h: _post(c, **h), 401, id="unauthorized"),
        pytest.param(
            lambda c, h: c.get("/foo", headers=h), 404, id="not-found"
        ),
        pytest.param(
            lambda c, h: c.post("/health", headers=h), 405, id="wrong-method"
        ),
        pytest.param(
            lambda c, h: _post(c, host="evil.example", **bearer(), **h),
            421,
            id="misdirected",
        ),
    ],
)
def test_valid_request_id_comes_back_and_is_logged(log_lines, send, status):
    with running_client() as client:
        response = send(client, {"X-Request-ID": "teste-1"})

    assert response.status_code == status
    assert response.headers.get_list("x-request-id") == ["teste-1"]
    [line] = http_lines(log_lines())
    assert (line["request_id"], line["status_code"]) == ("teste-1", status)


@pytest.mark.parametrize("header", [None, "", "a" * 65, "a b", "a_b"])
def test_missing_or_malformed_request_id_is_replaced(log_lines, header):
    headers = {} if header is None else {"X-Request-ID": header}

    with running_client() as client:
        response = client.get("/health", headers=headers)

    request_id = response.headers["x-request-id"]
    assert uuid.UUID(request_id).version == 4
    [line] = http_lines(log_lines())
    assert line["request_id"] == request_id


def test_request_line_has_the_expected_fields_without_the_query(log_lines):
    with running_client() as client:
        client.get("/foo?text=ZZQUERY", headers={"X-Request-ID": "q-1"})

    [line] = http_lines(log_lines())
    assert type(line.pop("duration_ms")) is int
    assert line.pop("timestamp")
    assert line == {
        "level": "INFO",
        "logger": "my_finance_mcp.api.middleware",
        "message": "http request",
        "request_id": "q-1",
        "method": "GET",
        "path": "/foo",
        "status_code": 404,
        "client_ip": "testclient",
    }


def test_long_path_is_cut(log_lines):
    with running_client() as client:
        client.get("/" + "a" * 300)

    [line] = http_lines(log_lines())
    assert line["path"] == "/" + "a" * 199


@pytest.mark.parametrize("path", ["/health", "/ready"])
def test_successful_health_checks_are_logged_in_debug(log_lines, path):
    with running_client() as client:
        response = client.get(path)

    assert response.status_code == 200
    [line] = http_lines(log_lines())
    assert (line["path"], line["level"]) == (path, "DEBUG")


def test_failing_readiness_is_logged_in_info(monkeypatch, log_lines):
    def unavailable(engine):
        raise DatabaseUnavailableError()

    monkeypatch.setattr(main, "read_schema_revisions", unavailable)

    with running_client() as client:
        response = client.get("/ready")

    assert response.status_code == 503
    [line] = http_lines(log_lines())
    assert (line["status_code"], line["level"]) == (503, "INFO")


def test_other_successful_requests_are_logged_in_info(log_lines):
    with running_client() as client:
        response = _post(client, **bearer())

    assert response.status_code == 200
    [line] = http_lines(log_lines())
    assert (line["path"], line["level"]) == ("/mcp", "INFO")


def test_unhandled_exception_keeps_the_id_and_hides_its_text(
    monkeypatch, log_lines
):
    def broken(engine, user_id):
        raise RuntimeError(MARKER)

    monkeypatch.setattr(main, "get_token_version", broken)

    with running_client() as client:
        response = _post(client, **bearer(), **{"X-Request-ID": "boom-1"})

    assert response.status_code == 500
    assert response.headers.get_list("x-request-id") == ["boom-1"]
    lines = log_lines()
    [request_line] = http_lines(lines)
    assert request_line["status_code"] == 500
    assert request_line["request_id"] == "boom-1"
    [error_line] = [
        line for line in lines if line["logger"] == "my_finance_mcp.api.errors"
    ]
    assert error_line["request_id"] == "boom-1"
    assert error_line["exception"]["type"] == "builtins.RuntimeError"
    assert MARKER not in json.dumps(lines)


def test_internal_error_envelope_carries_the_request_id(monkeypatch):
    # The MCP app answers its own failures; only a route of the project
    # reaches the handler that builds this envelope.
    def broken(engine):
        raise RuntimeError(MARKER)

    monkeypatch.setattr(main, "read_schema_revisions", broken)

    with running_client() as client:
        response = client.get("/ready", headers={"X-Request-ID": "boom-2"})

    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "INTERNAL", "message": "Erro interno."}
    }
    assert response.headers.get_list("x-request-id") == ["boom-2"]


def test_exception_after_the_response_started_is_logged_as_500(caplog):
    async def failing_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200})
        raise RuntimeError(MARKER)

    caplog.set_level(logging.INFO)
    client = TestClient(RequestContextMiddleware(failing_app))

    with pytest.raises(RuntimeError):
        client.get("/foo")

    [record] = [r for r in caplog.records if r.message == "http request"]
    assert record.status_code == 500


def test_token_rejection_carries_the_request_id(log_lines):
    headers = {"Authorization": "Bearer not-a-jwt", "X-Request-ID": "auth-1"}

    with running_client() as client:
        response = _post(client, **headers)

    assert response.status_code == 401
    [line] = [
        line
        for line in log_lines()
        if line["logger"] == "my_finance_mcp.auth.verifier"
    ]
    assert line["message"].startswith("token rejected reason=")
    assert line["request_id"] == "auth-1"


def test_consecutive_requests_do_not_share_an_id(log_lines):
    with running_client() as client:
        first = client.get("/health", headers={"X-Request-ID": "first"})
        second = client.get("/health")
        third = client.get("/health")

    ids = [r.headers["x-request-id"] for r in (first, second, third)]
    assert ids[0] == "first"
    assert len(set(ids)) == 3
    assert [line["request_id"] for line in http_lines(log_lines())] == ids
