"""Log line naming the MCP client that connects, over create_app."""

import pytest
from starlette.testclient import TestClient

from my_finance_mcp import main
from my_finance_mcp.config import Settings
from my_finance_mcp.main import create_app
from my_finance_mcp.server import app as server_app
from tests.unit.test_auth_http import (
    TOKEN_VERSION,
    TOOLS_LIST,
    _post,
    _token,
    _tool_call,
)
from tests.unit.test_main import _settings

MISSING = object()


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(main, "get_token_version", lambda *args: TOKEN_VERSION)


def initialize(client_info) -> dict:
    params = {"protocolVersion": "2025-11-25", "capabilities": {}}
    if client_info is not MISSING:
        params["clientInfo"] = client_info
    return {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": params}


def answers(*payloads) -> list[tuple[int, dict]]:
    with TestClient(create_app(_settings())) as client:
        responses = [
            _post(client, payload, Authorization=f"Bearer {_token()}")
            for payload in payloads
        ]
    return [(response.status_code, response.json()) for response in responses]


def client_lines(log_lines) -> list[dict]:
    return [line for line in log_lines() if line["message"] == "mcp client"]


def test_initialize_logs_the_client_name_and_version(log_lines):
    [(status, body)] = answers(
        initialize({"name": "claude-code", "version": "2.0.1"})
    )

    assert status == 200
    assert body["result"]["serverInfo"]["name"] == "my-finance-mcp"
    [line] = client_lines(log_lines)
    assert line.pop("timestamp")
    assert line.pop("request_id")
    assert line == {
        "level": "INFO",
        "logger": "my_finance_mcp.server.client_info",
        "message": "mcp client",
        "client_name": "claude-code",
        "client_version": "2.0.1",
    }


def test_long_name_and_version_are_cut(log_lines):
    answers(initialize({"name": "n" * 65, "version": "v" * 65}))

    [line] = client_lines(log_lines)
    assert line["client_name"] == "n" * 64
    assert line["client_version"] == "v" * 64


@pytest.mark.parametrize(
    ("client_info", "logged"),
    [
        (MISSING, None),
        (None, None),
        ("claude-code", None),
        ([], None),
        ({}, None),
        ({"name": ["x"], "version": 2}, None),
        ({"name": "claude-code", "version": 2}, {"client_name": "claude-code"}),
        ({"name": None, "version": "2.0"}, {"client_version": "2.0"}),
    ],
)
def test_malformed_client_info_is_omitted_and_changes_no_answer(
    monkeypatch, log_lines, client_info, logged
):
    observed = answers(initialize(client_info))
    lines = client_lines(log_lines)

    async def pass_through(ctx, call_next):
        return await call_next(ctx)

    monkeypatch.setattr(server_app, "log_client_info", pass_through)
    assert answers(initialize(client_info)) == observed

    fields = [
        {k: v for k, v in line.items() if k.startswith("client_")}
        for line in lines
    ]
    assert fields == ([] if logged is None else [logged])


def test_other_methods_do_not_log_the_client(monkeypatch, log_lines):
    # An unsupported schema answers the call without reaching a database.
    monkeypatch.setattr(main, "read_schema_revisions", lambda engine: [])
    listed, called = answers(TOOLS_LIST, _tool_call("get_date_context"))

    assert (listed[0], called[0]) == (200, 200)
    assert client_lines(log_lines) == []
