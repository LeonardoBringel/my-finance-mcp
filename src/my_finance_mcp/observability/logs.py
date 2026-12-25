"""Log records written as one JSON object per line, without user data."""

import json
import logging
import traceback
from datetime import datetime
from pathlib import PurePath

from my_finance_mcp.observability.request_id import request_id_var

# The only record attributes written besides the base ones. Anything else a
# library or a call site attaches is dropped, so user data cannot slip in.
EXTRA_FIELDS = (
    "tool",
    "status",
    "code",
    "duration_ms",
    "user_id",
    "jti",
    "method",
    "path",
    "status_code",
    "client_ip",
    "client_name",
    "client_version",
)


def describe_exception(exc: BaseException) -> dict:
    """Type, frames and causes of an exception, never its text.

    The text may quote a description or an amount from a transaction, so
    only what identifies the failing code is kept.
    """
    return _describe(exc, set())


def _describe(exc: BaseException, seen: set[int]) -> dict:
    # Exceptions may reference each other in a cycle; each is written once.
    seen.add(id(exc))
    description = {
        "type": f"{type(exc).__module__}.{type(exc).__qualname__}",
        "frames": [
            f"{PurePath(frame.f_code.co_filename).name}:{line}"
            f" in {frame.f_code.co_name}"
            for frame, line in traceback.walk_tb(exc.__traceback__)
        ],
    }
    if isinstance(exc, BaseExceptionGroup):
        description["exceptions"] = [
            _describe(inner, seen)
            for inner in exc.exceptions
            if id(inner) not in seen
        ]
    cause = exc.__cause__
    if cause is None and not exc.__suppress_context__:
        cause = exc.__context__
    if cause is not None and id(cause) not in seen:
        description["cause"] = _describe(cause, seen)
    return description


TRACEBACK_HEADER = "Traceback (most recent call last):"


def _message(record: logging.LogRecord) -> str:
    """The message without the text of an exception quoted by a library."""
    message = record.getMessage()
    if record.name == "asyncio":
        # The lines after the first one are reprs of the failed task and of
        # its exception.
        message = message.partition("\n")[0]
    # uvicorn logs a failed startup or shutdown as a traceback in plain text.
    # Nothing of it is kept: a cause that was never raised is written, text
    # included, before the header.
    if TRACEBACK_HEADER in message:
        return f"{TRACEBACK_HEADER} omitted"
    return message


class JsonFormatter(logging.Formatter):
    """One ASCII JSON object per record.

    exc_text is ignored on purpose: another handler may have cached the full
    traceback there, text included.
    """

    def format(self, record: logging.LogRecord) -> str:
        moment = datetime.fromtimestamp(record.created).astimezone()
        payload = {
            "timestamp": moment.isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": _message(record),
            "request_id": request_id_var.get(),
        }
        for name in EXTRA_FIELDS:
            payload[name] = getattr(record, name, None)
        if record.exc_info and record.exc_info[1] is not None:
            payload["exception"] = describe_exception(record.exc_info[1])
        return json.dumps(
            {
                name: value
                for name, value in payload.items()
                if value is not None
            }
        )


def _is_allowed(record: logging.LogRecord) -> bool:
    # Below INFO a library may log message bodies, which carry user data, so
    # LOG_LEVEL=DEBUG only opens up the project's own loggers.
    return record.levelno >= logging.INFO or (
        f"{record.name}.".startswith("my_finance_mcp.")
    )


def configure_logging(level: str) -> None:
    """Send every record to stderr as JSON, through the root logger.

    Safe to call again: the previous handler is replaced, so the stream is
    always the current stderr. Handlers installed by others are kept.
    """
    root = logging.getLogger()
    for handler in list(root.handlers):
        if isinstance(handler.formatter, JsonFormatter):
            root.removeHandler(handler)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(_is_allowed)
    root.addHandler(handler)
    root.setLevel(level)

    # uvicorn configures its own text handlers and level before the app is
    # created. Its records go through the root handler instead.
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
        logger.setLevel(logging.NOTSET)
    # With no handler to reach, uvicorn does not write its access log.
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
