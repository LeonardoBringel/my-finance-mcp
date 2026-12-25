"""Internal spans and the identification of the tool span."""

import pytest
from opentelemetry import trace
from opentelemetry.trace import StatusCode

from my_finance_mcp.observability import spans
from my_finance_mcp.observability.spans import (
    annotate_tool_span,
    internal_span,
    set_row_count,
)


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
