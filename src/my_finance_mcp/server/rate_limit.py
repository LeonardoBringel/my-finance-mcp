"""Per-user cap on tool calls, kept in memory."""

import math
import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

from my_finance_mcp.domain.errors import ToolInputError

WINDOW_SECONDS = 60


def _count(amount: int, noun: str) -> str:
    return f"{amount} {noun}" if amount == 1 else f"{amount} {noun}s"


class SlidingWindowLimiter:
    """Admits at most `limit` calls per user in any 60 seconds.

    The state belongs to the process, which is enough because the service
    runs with a single worker.
    """

    def __init__(
        self, limit: int, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._clock = clock
        self._calls: dict[int, deque[float]] = defaultdict(deque)
        # Tools run in worker threads, so checking and recording a call must
        # be one step.
        self._lock = threading.Lock()

    def __call__(self, user_id: int) -> None:
        """Record the call, or refuse it and leave the window untouched."""
        with self._lock:
            now = self._clock()
            calls = self._calls[user_id]
            while calls and now - calls[0] >= WINDOW_SECONDS:
                calls.popleft()
            if len(calls) < self._limit:
                calls.append(now)
                return
            # The oldest call is younger than the window, so this is at least 1.
            wait = math.ceil(WINDOW_SECONDS - (now - calls[0]))
        raise ToolInputError(
            "RATE_LIMITED",
            f"Limite de {_count(self._limit, 'chamada')} por minuto atingido.",
            f"Tente de novo em {_count(wait, 'segundo')}.",
        )
