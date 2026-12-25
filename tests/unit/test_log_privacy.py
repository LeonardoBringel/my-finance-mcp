"""No user data or secret reaches the log, with the real app in DEBUG."""

import asyncio
import json
import logging
import re

import psycopg
import pytest
import uvicorn
from starlette.testclient import TestClient
from uvicorn.lifespan.on import LifespanOn

from my_finance_mcp import main
from my_finance_mcp.config import Settings
from my_finance_mcp.data.user_data import DbUserData
from my_finance_mcp.main import create_app
from my_finance_mcp.observability.logs import JsonFormatter
from tests.unit.test_auth_http import TOKEN_VERSION, _post, _token
from tests.unit.test_catalog import (
    AGGREGATE_CALLS,
    B_MARKERS,
    BASE_CALLS,
    PATTERN_CALLS,
    SEPTEMBER,
    TRANSACTION_CALLS,
    USER_B,
    FixedClock,
    RecordsData,
)
from tests.unit.test_main import SETTINGS_VALUES, _settings

EVERY_TOOL = BASE_CALLS + AGGREGATE_CALLS + TRANSACTION_CALLS + PATTERN_CALLS
SECRETS = [
    SETTINGS_VALUES[name]
    for name in ("DB_PASSWORD", "FERNET_KEY", "MCP_TOKEN_SECRET")
]
EXCEPTION_MARKER = "ZZEXCTEXT 987654.32"


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def marked_data(monkeypatch):
    """Serves the user whose descriptions, category and amounts are marked."""
    monkeypatch.setattr(main, "SystemClock", FixedClock)
    monkeypatch.setattr(main, "read_schema_revisions", lambda engine: ["0009"])
    monkeypatch.setattr(main, "get_token_version", lambda *args: TOKEN_VERSION)
    monkeypatch.setattr(main, "DbUserData", lambda *args: RecordsData(USER_B))


@pytest.fixture
def exchange(log_lines, caplog):
    """Calls tools over HTTP and checks that the log holds none of the markers.

    Returns the raw answers and the log lines. The records are also checked
    one by one, which covers those that the handler left out of stderr.
    """

    def run(calls, markers=(), token=None) -> tuple[list, list[dict]]:
        token = token or _token(USER_B)
        app = create_app(_settings(LOG_LEVEL="DEBUG"))
        logging.getLogger().addHandler(caplog.handler)
        with TestClient(app) as client:
            responses = [
                _post(
                    client,
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": name, "arguments": arguments},
                    },
                    Authorization=f"Bearer {token}",
                )
                for name, arguments in calls
            ]

        lines = log_lines()
        written = json.dumps(lines)
        records = [JsonFormatter().format(record) for record in caplog.records]
        assert lines and records
        for marker in (*B_MARKERS, *SECRETS, token, "Bearer", *markers):
            assert marker not in written
            assert not any(marker in record for record in records)
        return responses, lines

    return run


def results(responses) -> list[dict]:
    assert [response.status_code for response in responses] == [200] * len(
        responses
    )
    return [response.json()["result"] for response in responses]


def test_successful_calls_leave_no_user_data_in_the_log(exchange):
    # Matching ignores case, so an answer with rows proves that both
    # arguments reached the search.
    search = {**SEPTEMBER, "text": "zzdescb", "categories": ["zzcatb"]}

    responses, lines = exchange(
        [*EVERY_TOOL, ("search_transactions", search)],
        markers=["zzdescb", "zzcatb"],
    )

    answers = results(responses)
    assert [answer["isError"] for answer in answers] == [False] * 12
    assert all(marker in json.dumps(answers) for marker in B_MARKERS)
    assert all(marker in json.dumps(answers[-1]) for marker in B_MARKERS)
    tool_lines = [line for line in lines if line["message"] == "tool call"]
    assert len({line["tool"] for line in tool_lines}) == 11
    assert len(tool_lines) == 12


def test_debug_lines_come_only_from_the_project(exchange):
    _, lines = exchange([("get_date_context", {})])

    # The SDK does log in DEBUG while serving a call.
    assert {
        line["logger"].split(".")[0]
        for line in lines
        if line["level"] == "DEBUG"
    } <= {"my_finance_mcp"}


def test_unknown_category_name_is_only_in_the_answer(exchange):
    arguments = {**SEPTEMBER, "categories": ["ZZCATARG"]}

    responses, lines = exchange(
        [("search_transactions", arguments)], markers=["ZZCATARG"]
    )

    [answer] = results(responses)
    assert "ZZCATARG" in answer["content"][0]["text"]
    assert "UNKNOWN_CATEGORY" in [line.get("code") for line in lines]


def test_argument_outside_the_schema_is_only_in_the_answer(exchange):
    arguments = {**SEPTEMBER, "limit": "ZZBADARG"}

    responses, lines = exchange(
        [("search_transactions", arguments)], markers=["ZZBADARG"]
    )

    [answer] = results(responses)
    assert answer["isError"] is True
    assert "ZZBADARG" in answer["content"][0]["text"]
    assert any("rejected arguments" in line["message"] for line in lines)


def exception_types(description) -> list[str]:
    types = []
    while description:
        types.append(description["type"])
        description = description.get("cause")
    return types


def test_unexpected_exception_is_located_without_its_text(
    exchange, monkeypatch
):
    def fail(self):
        raise RuntimeError(EXCEPTION_MARKER)

    monkeypatch.setattr(RecordsData, "categories", fail)

    responses, lines = exchange(
        [("list_categories", {})], markers=[EXCEPTION_MARKER, "ZZEXCTEXT"]
    )

    [answer] = results(responses)
    assert answer["isError"] is True
    [failure] = [line for line in lines if "exception" in line]
    assert "builtins.RuntimeError" in exception_types(failure["exception"])
    assert re.search(r"test_log_privacy\.py:\d+ in fail", json.dumps(failure))


def test_driver_error_does_not_reveal_the_connection_secrets(
    exchange, monkeypatch
):
    def refuse(*args, **kwargs):
        raise psycopg.OperationalError(f"refused: {args} {kwargs} {SECRETS}")

    monkeypatch.setattr(psycopg, "connect", refuse)
    monkeypatch.setattr(main, "DbUserData", DbUserData)

    responses, lines = exchange([("list_categories", {})])

    [answer] = results(responses)
    assert answer["isError"] is True
    [failure] = [line for line in lines if "exception" in line]
    assert "psycopg.OperationalError" in exception_types(failure["exception"])


@pytest.mark.parametrize("phase", ["startup", "shutdown"])
@pytest.mark.parametrize("failure_type", [RuntimeError, SystemExit])
def test_failed_startup_or_shutdown_is_located_without_its_text(
    log_lines, monkeypatch, phase, failure_type
):
    app = create_app(_settings())

    def fail(*args, **kwargs):
        # A cause that was never raised is the first thing a traceback shows.
        raise failure_type(EXCEPTION_MARKER) from ValueError(EXCEPTION_MARKER)

    if phase == "startup":
        monkeypatch.setattr(app.state.mcp.session_manager, "run", fail)
    else:
        monkeypatch.setattr(app.state.engine, "dispose", fail)

    async def serve():
        lifespan = LifespanOn(uvicorn.Config(app, log_config=None))
        await lifespan.startup()
        await lifespan.shutdown()

    asyncio.run(serve())

    lines = log_lines()
    assert "ZZEXCTEXT" not in json.dumps(lines)
    assert f"Application {phase} failed. Exiting." in [
        line["message"] for line in lines
    ]
    [failure] = [line for line in lines if "exception" in line]
    assert exception_types(failure["exception"]) == [
        f"builtins.{failure_type.__name__}",
        "builtins.ValueError",
    ]
    assert re.search(r"test_log_privacy\.py:\d+ in fail", json.dumps(failure))


@pytest.mark.parametrize("rejected", ["garbage", "revoked"])
def test_rejected_token_is_not_in_the_log(exchange, rejected):
    token = {
        "garbage": "ZZTOKEN.not.jwt",
        "revoked": _token(USER_B, TOKEN_VERSION - 1),
    }[rejected]

    responses, lines = exchange([("get_date_context", {})], token=token)

    assert [response.status_code for response in responses] == [401]
    assert any(
        line["message"].startswith("token rejected reason=") for line in lines
    )
