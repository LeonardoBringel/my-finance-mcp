"""MCP endpoint mounted in the app factory, over the real lifespan."""

import json
import time
from contextlib import asynccontextmanager

import pytest
from starlette.testclient import TestClient

from my_finance_mcp import main
from my_finance_mcp.auth.tokens import issue_token
from my_finance_mcp.config import Settings
from my_finance_mcp.data.db import DatabaseUnavailableError
from my_finance_mcp.main import create_app
from tests.unit.test_main import _settings

ALLOWED_HOST = "finance-mcp.x.ts.net"

USER_ID = 42
TOKEN_VERSION = 3

# Stateless mode needs no initialize: each POST is served by a fresh,
# born-ready transport. The version header is optional, but when present it
# must be a revision the SDK accepts for the handshake era.
TOOLS_LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
    "MCP-Protocol-Version": "2025-11-25",
}
# JSON-RPC version, request id and sorted tool names of a tools/list answer.
TOOLS_LIST_RESULT = (
    "2.0",
    1,
    [
        "compare_periods",
        "detect_anomalies",
        "detect_recurring_expenses",
        "get_date_context",
        "get_installments_overview",
        "get_monthly_trend",
        "get_period_summary",
        "get_spending_by_category",
        "get_top_descriptions",
        "list_categories",
        "search_transactions",
    ],
)

MAX_BODY_BYTES = 65536

NOT_FOUND_BODY = {
    "error": {"code": "NOT_FOUND", "message": "Recurso não encontrado."}
}
METHOD_NOT_ALLOWED_BODY = {
    "error": {"code": "METHOD_NOT_ALLOWED", "message": "Método não permitido."}
}


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def known_user(monkeypatch):
    """Stands in for the users lookup, so /mcp accepts the test token."""

    def token_version(engine, user_id):
        return TOKEN_VERSION if user_id == USER_ID else None

    monkeypatch.setattr(main, "get_token_version", token_version)


def _bearer() -> dict[str, str]:
    token = issue_token(_settings(), USER_ID, TOKEN_VERSION, 1, time.time())
    return {"Authorization": f"Bearer {token}"}


def _client(settings: Settings | None = None) -> tuple[TestClient, list]:
    """Client over create_app, with the MCP tools/list method spied on."""
    app = create_app(settings or _settings())
    mcp = app.state.mcp
    original_list_tools = mcp.list_tools
    calls = []

    async def spy_list_tools():
        calls.append("tools/list")
        return await original_list_tools()

    mcp.list_tools = spy_list_tools
    return TestClient(app), calls


def _post_mcp(client: TestClient, host: str = ALLOWED_HOST, **headers):
    return client.post(
        "/mcp",
        content=json.dumps(TOOLS_LIST).encode(),
        headers={**MCP_HEADERS, **_bearer(), "Host": host, **headers},
    )


def _listed_tools(response) -> tuple:
    body = response.json()
    names = sorted(tool["name"] for tool in body["result"]["tools"])
    return body["jsonrpc"], body["id"], names


def _tools_list_body(size: int) -> bytes:
    raw = json.dumps(TOOLS_LIST).encode()
    # Whitespace before the closing brace keeps the JSON-RPC body valid.
    return raw[:-1] + b" " * (size - len(raw)) + b"}"


def test_tools_list_over_http_returns_the_result():
    client, calls = _client()

    with client:
        response = _post_mcp(client)

    assert response.status_code == 200
    assert _listed_tools(response) == TOOLS_LIST_RESULT
    assert calls == ["tools/list"]


def test_mcp_response_has_no_session_id():
    client, _ = _client()

    with client:
        response = _post_mcp(client)

    assert response.status_code == 200
    assert "mcp-session-id" not in response.headers


def test_mcp_response_is_json():
    client, _ = _client()

    with client:
        response = _post_mcp(client)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"


def test_health_answers_outside_the_mcp_host_allowlist():
    client, _ = _client()

    with client:
        response = client.get("/health", headers={"Host": "localhost:8000"})

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_answers_outside_the_mcp_host_allowlist(monkeypatch):
    monkeypatch.setattr(main, "read_schema_revisions", lambda engine: ["0009"])
    client, _ = _client()

    with client:
        response = client.get("/ready", headers={"Host": "localhost:8000"})

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "schema_revisions": ["0009"]}


def test_ready_failure_keeps_its_envelope_with_the_mcp_mounted(monkeypatch):
    def unavailable(engine):
        raise DatabaseUnavailableError()

    monkeypatch.setattr(main, "read_schema_revisions", unavailable)
    client, _ = _client()

    with client:
        response = client.get("/ready", headers={"Host": "localhost:8000"})

    assert response.status_code == 503
    assert response.json() == {
        "error": {
            "code": "DB_UNAVAILABLE",
            "message": "Banco de dados indisponível.",
        }
    }


@pytest.mark.parametrize(
    "allowed_hosts, host",
    [
        ([ALLOWED_HOST], "evil.example"),
        ([ALLOWED_HOST], "finance-mcp.x.ts.net.evil.example"),
        (["finance-mcp.x.ts.net:*"], "finance-mcp.x.ts.net"),
    ],
)
def test_host_outside_the_allowlist_is_misdirected(allowed_hosts, host):
    client, calls = _client(_settings(MCP_ALLOWED_HOSTS=allowed_hosts))

    with client:
        response = _post_mcp(client, host=host)

    assert response.status_code == 421
    assert calls == []


def test_host_with_port_matches_a_wildcard_port_item():
    client, calls = _client(
        _settings(MCP_ALLOWED_HOSTS=["finance-mcp.x.ts.net:*"])
    )

    with client:
        response = _post_mcp(client, host="finance-mcp.x.ts.net:443")

    assert response.status_code == 200
    assert _listed_tools(response) == TOOLS_LIST_RESULT
    assert calls == ["tools/list"]


def test_origin_outside_the_allowlist_is_forbidden():
    client, calls = _client()

    with client:
        response = _post_mcp(client, Origin="https://evil.example")

    assert response.status_code == 403
    assert calls == []


def test_origin_in_the_allowlist_is_processed():
    client, calls = _client(
        _settings(MCP_ALLOWED_ORIGINS=["https://finance-mcp.x.ts.net"])
    )

    with client:
        response = _post_mcp(client, Origin="https://finance-mcp.x.ts.net")

    assert response.status_code == 200
    assert _listed_tools(response) == TOOLS_LIST_RESULT
    assert calls == ["tools/list"]


def test_body_over_the_limit_is_rejected():
    body = _tools_list_body(MAX_BODY_BYTES + 1)
    client, calls = _client()

    with client:
        response = client.post(
            "/mcp",
            content=body,
            headers={**MCP_HEADERS, **_bearer(), "Host": ALLOWED_HOST},
        )

    assert len(body) == 65537
    assert response.status_code == 413
    assert calls == []


def test_body_at_the_limit_is_not_rejected():
    body = _tools_list_body(MAX_BODY_BYTES)
    client, calls = _client()

    with client:
        response = client.post(
            "/mcp",
            content=body,
            headers={**MCP_HEADERS, **_bearer(), "Host": ALLOWED_HOST},
        )

    assert len(body) == 65536
    assert response.status_code == 200
    assert calls == ["tools/list"]


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
def test_unknown_path_returns_the_not_found_envelope(method):
    client, _ = _client()

    with client:
        response = client.request(method, "/foo")

    assert response.status_code == 404
    assert response.json() == NOT_FOUND_BODY


@pytest.mark.parametrize("path", ["/health", "/ready"])
def test_post_on_health_routes_is_method_not_allowed(path):
    client, _ = _client()

    with client:
        response = client.post(path)

    assert response.status_code == 405
    assert response.json() == METHOD_NOT_ALLOWED_BODY
    assert sorted(response.headers["allow"].split(", ")) == ["GET", "HEAD"]


def test_path_above_a_declared_path_is_not_found():
    client, _ = _client()

    with client:
        response = client.get("/.well-known/oauth-protected-resource")

    assert response.status_code == 404
    assert response.json() == NOT_FOUND_BODY


@pytest.mark.parametrize("method", ["HEAD", "OPTIONS", "PATCH", "PUT"])
def test_methods_the_sdk_refuses_get_its_own_answer(method):
    client, calls = _client()

    with client:
        response = client.request(
            method,
            "/mcp",
            headers={**MCP_HEADERS, **_bearer(), "Host": ALLOWED_HOST},
        )

    assert response.status_code == 405
    # The SDK lists its methods; a route of the project would not.
    assert response.headers["allow"] == "GET, POST, DELETE"
    assert calls == []


def test_post_on_the_resource_metadata_gets_the_plain_answer_of_the_sdk():
    client, _ = _client()

    with client:
        response = client.post("/.well-known/oauth-protected-resource/mcp")

    assert response.status_code == 405
    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    assert response.text == "Method Not Allowed"


def test_health_and_mcp_answer_under_a_root_path():
    app = create_app(_settings())

    with TestClient(app, root_path="/finance") as client:
        health = client.get("/finance/health")
        listed = client.post(
            "/finance/mcp",
            content=json.dumps(TOOLS_LIST).encode(),
            headers={**MCP_HEADERS, **_bearer(), "Host": ALLOWED_HOST},
        )

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert listed.status_code == 200
    assert _listed_tools(listed) == TOOLS_LIST_RESULT


def _spy_shutdown(monkeypatch, app, events, fail: bool = False):
    session_manager = app.state.mcp.session_manager
    original_run = session_manager.run

    @asynccontextmanager
    async def spy_run():
        async with original_run():
            yield
        events.append("session manager closed")
        if fail:
            raise RuntimeError("session manager shutdown failed")

    monkeypatch.setattr(session_manager, "run", spy_run)
    monkeypatch.setattr(
        app.state.engine,
        "dispose",
        lambda *args, **kwargs: events.append("engine disposed"),
    )


def test_shutdown_closes_the_session_manager_before_disposing(monkeypatch):
    app = create_app(_settings())
    events = []
    _spy_shutdown(monkeypatch, app, events)

    with TestClient(app) as client:
        # The real session manager is running: requests reach the server.
        response = _post_mcp(client)
        assert response.status_code == 200
        assert events == []

    assert events == ["session manager closed", "engine disposed"]


class SpyTracerProvider:
    def __init__(self, events, fail: bool = False) -> None:
        self._events = events
        self._fail = fail

    def shutdown(self) -> None:
        self._events.append("tracer provider closed")
        if self._fail:
            raise RuntimeError("tracer provider shutdown failed")


def test_shutdown_exports_pending_spans_between_the_other_steps(monkeypatch):
    app = create_app(_settings())
    events = []
    _spy_shutdown(monkeypatch, app, events)
    app.state.tracer_provider = SpyTracerProvider(events)

    with TestClient(app):
        assert events == []

    assert events == [
        "session manager closed",
        "tracer provider closed",
        "engine disposed",
    ]


def test_engine_is_disposed_when_the_tracer_provider_fails(monkeypatch):
    app = create_app(_settings())
    events = []
    _spy_shutdown(monkeypatch, app, events)
    app.state.tracer_provider = SpyTracerProvider(events, fail=True)

    with pytest.raises(RuntimeError, match="tracer provider shutdown failed"):
        with TestClient(app):
            pass

    assert events[-1] == "engine disposed"


def test_engine_is_disposed_when_the_session_manager_fails(monkeypatch):
    app = create_app(_settings())
    events = []
    _spy_shutdown(monkeypatch, app, events, fail=True)

    with pytest.raises(RuntimeError, match="session manager shutdown failed"):
        with TestClient(app):
            pass

    assert events == ["session manager closed", "engine disposed"]
