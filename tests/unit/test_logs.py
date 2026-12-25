"""JSON log lines: fields, exceptions without their text and the handler."""

import asyncio
import gc
import json
import logging
import logging.config
import re
import sys
import traceback
from datetime import datetime

import pytest
import uvicorn.config

from my_finance_mcp.observability.logs import (
    EXTRA_FIELDS,
    JsonFormatter,
    configure_logging,
    describe_exception,
)
from my_finance_mcp.observability.request_id import request_id_var

MARKER = "ZZSECRET-exception-text"


@pytest.fixture
def request_id():
    reset = request_id_var.set("req-1")
    yield "req-1"
    request_id_var.reset(reset)


def make_record(
    message="hello", *args, exc_info=None, level=logging.INFO, **extra
):
    logger = logging.getLogger("my_finance_mcp.sample")
    return logger.makeRecord(
        logger.name, level, __file__, 1, message, args, exc_info, extra=extra
    )


def format_line(record) -> str:
    line = JsonFormatter().format(record)
    assert "\n" not in line
    return line


def formatted(record) -> dict:
    return json.loads(format_line(record))


def test_record_becomes_a_json_object_with_the_base_fields():
    record = make_record("hello %s", "world", level=logging.WARNING)
    record.created = 1798045391.1239

    payload = formatted(record)

    assert list(payload) == ["timestamp", "level", "logger", "message"]
    assert payload["level"] == "WARNING"
    assert payload["logger"] == "my_finance_mcp.sample"
    assert payload["message"] == "hello world"
    assert re.fullmatch(
        r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.123[+-]\d\d:\d\d",
        payload["timestamp"],
    )
    moment = datetime.fromisoformat(payload["timestamp"])
    assert moment.timestamp() == pytest.approx(1798045391.123, abs=1e-5)


def test_request_id_is_present_only_inside_a_request(request_id):
    assert formatted(make_record())["request_id"] == request_id

    request_id_var.set(None)

    assert "request_id" not in formatted(make_record())


def test_listed_extra_fields_keep_their_type():
    extra = {
        "tool": "get_period_summary",
        "status": "error",
        "code": "INTERNAL",
        "duration_ms": 41,
        "user_id": 42,
        "jti": "b1f0",
        "method": "POST",
        "path": "/mcp",
        "status_code": 200,
        "client_ip": "192.0.2.7",
        "client_name": "claude-code",
        "client_version": "2.0",
    }

    payload = formatted(make_record(**extra))

    assert set(extra) == set(EXTRA_FIELDS)
    assert {name: payload[name] for name in extra} == extra
    assert type(payload["duration_ms"]) is int
    assert type(payload["user_id"]) is int


def test_zero_is_a_value_and_none_is_not():
    payload = formatted(make_record(duration_ms=0, user_id=None))

    assert payload["duration_ms"] == 0
    assert "user_id" not in payload


def test_unlisted_attributes_are_dropped():
    record = make_record(color_message="\x1b[1mhello", description=MARKER)

    line = format_line(record)

    assert set(json.loads(line)) == {"timestamp", "level", "logger", "message"}
    assert MARKER not in line


def test_line_breaks_and_invalid_characters_stay_in_one_ascii_line():
    record = make_record("first\nsecond\r\u2028ção", path="/\ud800\n")

    line = format_line(record)

    assert line.isascii()
    assert len(line.splitlines()) == 1
    payload = json.loads(line)
    assert payload["message"] == "first\nsecond\r\u2028ção"
    assert payload["path"] == "/\ud800\n"


def raise_marker():
    raise ValueError(MARKER)


def caught(action) -> BaseException:
    try:
        action()
    except BaseException as exc:
        return exc
    raise AssertionError("the action did not raise")


def raise_with_cause():
    try:
        raise_marker()
    except ValueError as exc:
        raise RuntimeError(MARKER) from exc


def raise_with_context():
    try:
        raise_marker()
    except ValueError:
        raise RuntimeError(MARKER)


def raise_without_context():
    try:
        raise_marker()
    except ValueError:
        raise RuntimeError(MARKER) from None


FRAME = re.compile(r"test_logs\.py:\d+ in (\w+)")


def functions(description) -> list[str]:
    """Function names of the frames, which must all be `file:line in name`."""
    matches = [FRAME.fullmatch(frame) for frame in description["frames"]]
    assert all(matches), description["frames"]
    return [match.group(1) for match in matches]


def test_exception_has_its_type_and_frames_without_the_text():
    exc = caught(raise_marker)
    record = make_record("failed", exc_info=(type(exc), exc, exc.__traceback__))

    line = format_line(record)

    assert MARKER not in line
    description = json.loads(line)["exception"]
    assert set(description) == {"type", "frames"}
    assert description["type"] == "builtins.ValueError"
    assert functions(description) == ["caught", "raise_marker"]
    line_number = exc.__traceback__.tb_next.tb_lineno
    assert description["frames"][-1] == (
        f"test_logs.py:{line_number} in raise_marker"
    )


@pytest.mark.parametrize("action", [raise_with_cause, raise_with_context])
def test_cause_and_implicit_context_are_described(action):
    description = describe_exception(caught(action))

    assert set(description) == {"type", "frames", "cause"}
    assert description["type"] == "builtins.RuntimeError"
    assert functions(description) == ["caught", action.__name__]
    cause = description["cause"]
    assert set(cause) == {"type", "frames"}
    assert cause["type"] == "builtins.ValueError"
    assert functions(cause) == [action.__name__, "raise_marker"]
    assert MARKER not in json.dumps(description)


def test_explicit_cause_wins_over_the_context():
    exc = RuntimeError(MARKER)
    exc.__context__ = KeyError(MARKER)
    exc.__cause__ = ValueError(MARKER)

    assert describe_exception(exc)["cause"]["type"] == "builtins.ValueError"


def test_suppressed_context_is_left_out():
    description = describe_exception(caught(raise_without_context))

    assert set(description) == {"type", "frames"}


def test_group_lists_each_of_its_exceptions():
    group = ExceptionGroup(
        MARKER, [caught(raise_marker), caught(raise_with_cause)]
    )

    description = describe_exception(group)

    assert description["type"] == "builtins.ExceptionGroup"
    assert "cause" not in description
    first, second = description["exceptions"]
    assert first["type"] == "builtins.ValueError"
    assert second["type"] == "builtins.RuntimeError"
    assert second["cause"]["type"] == "builtins.ValueError"
    assert MARKER not in json.dumps(description)


def test_circular_causes_describe_each_exception_once():
    first, second = ValueError(MARKER), KeyError(MARKER)
    first.__cause__, second.__cause__ = second, first

    assert describe_exception(first) == {
        "type": "builtins.ValueError",
        "frames": [],
        "cause": {"type": "builtins.KeyError", "frames": []},
    }


def test_exception_repeated_inside_a_group_is_described_once():
    inner = ValueError(MARKER)
    group = ExceptionGroup(MARKER, [inner, KeyError(MARKER)])
    inner.__cause__ = group

    description = describe_exception(group)

    assert [e["type"] for e in description["exceptions"]] == [
        "builtins.ValueError",
        "builtins.KeyError",
    ]
    assert "cause" not in description["exceptions"][0]


def test_group_member_that_caused_another_member_is_described_once():
    cause = ValueError(MARKER)
    failure = RuntimeError(MARKER)
    failure.__cause__ = cause

    description = describe_exception(ExceptionGroup(MARKER, [failure, cause]))

    assert description["exceptions"] == [
        {
            "type": "builtins.RuntimeError",
            "frames": [],
            "cause": {"type": "builtins.ValueError", "frames": []},
        }
    ]


def test_text_cached_by_another_handler_is_not_written():
    exc = caught(raise_marker)
    record = make_record("failed", exc_info=(type(exc), exc, exc.__traceback__))
    logging.Formatter().format(record)
    assert MARKER in record.exc_text

    assert MARKER not in format_line(record)


def raise_with_unraised_cause():
    raise RuntimeError(MARKER) from ValueError(MARKER)


def raise_group():
    raise ExceptionGroup(MARKER, [ValueError(MARKER)])


@pytest.mark.parametrize(
    "action", [raise_with_cause, raise_with_unraised_cause, raise_group]
)
def test_traceback_quoted_in_the_message_is_left_out(action):
    quoted = "".join(traceback.format_exception(caught(action)))
    assert MARKER in quoted

    line = format_line(make_record(quoted))

    assert MARKER not in line
    assert json.loads(line)["message"] == (
        "Traceback (most recent call last): omitted"
    )


def test_unread_task_failure_is_described_without_its_text(emitted):
    configure_logging("INFO")

    async def fail():
        raise RuntimeError(MARKER)

    async def leave_a_failed_task_behind():
        task = asyncio.ensure_future(fail())
        await asyncio.wait([task])
        del task
        gc.collect()

    asyncio.run(leave_a_failed_task_behind())

    [line] = emitted()
    assert line["logger"] == "asyncio"
    assert line["message"] == "Task exception was never retrieved"
    assert line["exception"]["type"] == "builtins.RuntimeError"
    assert functions(line["exception"]) == ["fail"]
    assert MARKER not in json.dumps(line)


def test_exc_info_without_an_active_exception_is_ignored():
    record = make_record("failed", exc_info=sys.exc_info())

    assert "exception" not in formatted(record)


CONFIGURED_LOGGERS = ("", "uvicorn", "uvicorn.error", "uvicorn.access")


@pytest.fixture
def restore_loggers():
    loggers = [logging.getLogger(name) for name in CONFIGURED_LOGGERS]
    saved = [(log.level, list(log.handlers), log.propagate) for log in loggers]
    yield
    for log, (level, handlers, propagate) in zip(loggers, saved):
        log.setLevel(level)
        log.handlers[:] = handlers
        log.propagate = propagate


@pytest.fixture
def emitted(restore_loggers, capsys):
    """Reads what reached stderr since the last read, one object per line."""

    def read() -> list[dict]:
        captured = capsys.readouterr()
        assert captured.out == ""
        return [json.loads(line) for line in captured.err.splitlines()]

    return read


def test_configuring_twice_keeps_one_handler_and_the_foreign_ones(emitted):
    root = logging.getLogger()
    foreign = logging.NullHandler()
    root.handlers[:] = [foreign]

    configure_logging("INFO")
    configure_logging("INFO")

    assert len(root.handlers) == 2
    assert root.handlers[0] is foreign
    logging.getLogger("my_finance_mcp.x").info("once")
    assert [line["message"] for line in emitted()] == ["once"]


def test_uvicorn_records_are_written_once_as_json(emitted):
    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)

    configure_logging("INFO")
    logging.getLogger("uvicorn.error").info(
        "Started on %s", "port", extra={"color_message": "\x1b[1mStarted"}
    )

    [line] = emitted()
    assert set(line) == {"timestamp", "level", "logger", "message"}
    assert (line["logger"], line["level"], line["message"]) == (
        "uvicorn.error",
        "INFO",
        "Started on port",
    )


def test_uvicorn_access_log_has_no_handler_to_reach(emitted):
    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)
    assert logging.getLogger("uvicorn.access").hasHandlers()

    configure_logging("DEBUG")

    # uvicorn turns its access log off when this is false.
    assert not logging.getLogger("uvicorn.access").hasHandlers()


def test_debug_applies_only_to_the_project_loggers(emitted):
    configure_logging("DEBUG")

    for name in ("my_finance_mcp", "my_finance_mcp.x"):
        logging.getLogger(name).debug("project debug")
    for name in ("mcp.x", "my_finance_mcp_other", "root"):
        logging.getLogger(name).debug("library debug")
    logging.getLogger("mcp.x").info("library info")

    assert [(line["logger"], line["message"]) for line in emitted()] == [
        ("my_finance_mcp", "project debug"),
        ("my_finance_mcp.x", "project debug"),
        ("mcp.x", "library info"),
    ]


def test_records_below_the_configured_level_are_not_written(emitted):
    logging.config.dictConfig(uvicorn.config.LOGGING_CONFIG)

    configure_logging("ERROR")
    for name in ("my_finance_mcp.x", "uvicorn.error"):
        logging.getLogger(name).info("quiet")
        logging.getLogger(name).error("loud")

    assert [(line["logger"], line["message"]) for line in emitted()] == [
        ("my_finance_mcp.x", "loud"),
        ("uvicorn.error", "loud"),
    ]
