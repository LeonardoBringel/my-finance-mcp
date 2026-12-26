"""Internal spans and the identification of the tool span."""

import threading

import pytest
from opentelemetry import trace
from opentelemetry.trace import SpanKind, StatusCode
from starlette.testclient import TestClient

from my_finance_mcp import main
from my_finance_mcp.auth.identity import AuthenticatedUser
from my_finance_mcp.config import Settings
from my_finance_mcp.data.user_data import DbUserData
from my_finance_mcp.domain.errors import ToolInputError
from my_finance_mcp.main import create_app
from my_finance_mcp.observability import spans
from my_finance_mcp.observability.spans import (
    annotate_tool_span,
    internal_span,
    set_row_count,
)
from my_finance_mcp.server.app import build_mcp_server
from my_finance_mcp.server.runtime import ToolRuntime, admit_every_call
from tests.unit.db_fakes import FakeEngine
from tests.unit.test_auth_http import (
    TOKEN_VERSION,
    USER_ID,
    _post,
    _token,
    _tool_call,
)
from tests.unit.test_catalog import SEPTEMBER, FixedClock, RecordsData
from tests.unit.test_main import _settings
from tests.unit.test_mcp_server import with_client


def test_internal_span_is_a_child_of_the_current_span(finished_spans):
    with spans._tracer.start_as_current_span("tool") as parent:
        with internal_span("db.query", "categories") as span:
            set_row_count(span, 3)

    query, tool = finished_spans()
    assert query.name == "db.query"
    assert query.parent == parent.get_span_context()
    assert dict(query.attributes) == {
        "app.table": "categories",
        "app.row_count": 3,
    }
    assert query.status.status_code is StatusCode.UNSET
    assert tool.name == "tool"


def test_row_count_is_absent_unless_informed(finished_spans):
    with internal_span("decrypt", "transactions"):
        pass

    [span] = finished_spans()
    assert dict(span.attributes) == {"app.table": "transactions"}


def test_exception_marks_the_span_without_its_text_and_propagates(
    finished_spans,
):
    error = ValueError("ZZEXCTEXT")

    with pytest.raises(ValueError) as exc_info:
        with internal_span("db.query", "transactions"):
            raise error

    assert exc_info.value is error
    [span] = finished_spans()
    assert span.status.status_code is StatusCode.ERROR
    assert span.status.description is None
    assert span.events == ()
    assert "ZZEXCTEXT" not in span.to_json()


@pytest.mark.parametrize(
    "call,expected",
    [
        (
            (42, "call-1", "RATE_LIMITED"),
            {
                "user.id": "42",
                "app.request_id": "call-1",
                "app.error_code": "RATE_LIMITED",
            },
        ),
        ((42, "call-1", None), {"user.id": "42", "app.request_id": "call-1"}),
        ((None, None, "INTERNAL"), {"app.error_code": "INTERNAL"}),
    ],
)
def test_tool_span_gets_only_the_known_attributes(
    finished_spans, call, expected
):
    with spans._tracer.start_as_current_span("tool"):
        annotate_tool_span(*call)

    [span] = finished_spans()
    assert dict(span.attributes) == expected


def tool_span(finished_spans, name):
    [span] = [
        span
        for span in finished_spans()
        if span.name == f"tools/call {name}" and span.kind is SpanKind.SERVER
    ]
    return span


class FailingData(RecordsData):
    def categories(self):
        raise RuntimeError("ZZEXCTEXT")


def refuse_every_call(user_id: int) -> None:
    raise ToolInputError("RATE_LIMITED", "Limite atingido.", "Espere.")


@pytest.mark.parametrize(
    "name,arguments,data,rate_limit,error_code",
    [
        ("list_categories", {}, RecordsData, admit_every_call, None),
        (
            "search_transactions",
            {**SEPTEMBER, "categories": ["ZZCATARG"]},
            RecordsData,
            admit_every_call,
            "UNKNOWN_CATEGORY",
        ),
        (
            "list_categories",
            {},
            RecordsData,
            refuse_every_call,
            "RATE_LIMITED",
        ),
        ("list_categories", {}, FailingData, admit_every_call, "INTERNAL"),
    ],
    ids=["success", "business-error", "rate-limited", "exception"],
)
def test_tool_span_identifies_the_caller_and_the_outcome(
    finished_spans, name, arguments, data, rate_limit, error_code
):
    runtime = ToolRuntime(
        FixedClock(),
        schema_check=lambda: None,
        user_data=lambda user_id, cache: data(user_id),
        identity=lambda: AuthenticatedUser(user_id=USER_ID, jti="j-1"),
        rate_limit=rate_limit,
    )

    async def action(client):
        return await client.call_tool(name, arguments)

    result = with_client(build_mcp_server(runtime), action)

    assert result.is_error is (error_code is not None)
    attributes = tool_span(finished_spans, name).attributes
    assert attributes["user.id"] == str(USER_ID)
    assert attributes.get("app.error_code") == error_code


@pytest.fixture
def isolated_env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in Settings.model_fields:
        monkeypatch.delenv(name, raising=False)


def test_query_of_a_tool_is_a_child_of_its_span(
    isolated_env, monkeypatch, finished_spans
):
    threads = []

    def user_data(engine, fernet, user_id, cache):
        threads.append(threading.current_thread())
        return DbUserData(FakeEngine(), fernet, user_id, cache)

    monkeypatch.setattr(main, "read_schema_revisions", lambda engine: ["0009"])
    monkeypatch.setattr(main, "get_token_version", lambda *args: TOKEN_VERSION)
    monkeypatch.setattr(main, "DbUserData", user_data)

    async def note_loop_thread(ctx, call_next):
        threads.append(threading.current_thread())
        return await call_next(ctx)

    app = create_app(_settings())
    app.state.mcp.middleware.append(note_loop_thread)
    with TestClient(app) as client:
        response = _post(
            client,
            _tool_call("list_categories"),
            **{
                "Authorization": f"Bearer {_token()}",
                "X-Request-ID": "call-1",
            },
        )

    assert response.json()["result"]["isError"] is False
    # The tool ran outside the thread that opened its span.
    loop_thread, tool_thread = threads
    assert loop_thread is not tool_thread
    tool = tool_span(finished_spans, "list_categories")
    assert tool.attributes["app.request_id"] == "call-1"
    internal = [
        span
        for span in finished_spans()
        if span.name in ("db.query", "decrypt")
    ]
    assert {span.name for span in internal} == {"db.query", "decrypt"}
    assert all(span.parent == tool.context for span in internal)


def test_without_a_provider_nothing_is_recorded():
    error = ValueError("boom")

    with internal_span("db.query", "categories") as span:
        set_row_count(span, 3)
        annotate_tool_span(42, "call-1", None)
    with pytest.raises(ValueError) as exc_info:
        with internal_span("db.query", "categories"):
            raise error

    assert span.is_recording() is False
    assert trace.get_current_span() is trace.INVALID_SPAN
    assert exc_info.value is error
