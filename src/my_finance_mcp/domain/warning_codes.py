"""Warnings a tool result may carry, in the order they are published."""

from typing import Literal

WarningCode = Literal[
    "NO_DATA",
    "PARTIAL_PERIOD",
    "INCLUDES_FUTURE",
    "SKIPPED_INVALID_ROWS",
    "INSUFFICIENT_HISTORY",
    "OVERLAPPING_PERIODS",
]
