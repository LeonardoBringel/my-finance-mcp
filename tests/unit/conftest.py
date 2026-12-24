"""Fixtures shared by the tests that read the log as an operator would."""

import json
import logging

import pytest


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
