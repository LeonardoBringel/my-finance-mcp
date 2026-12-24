"""Sliding window that caps the tool calls of each user."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from my_finance_mcp.domain.errors import ToolInputError
from my_finance_mcp.server.rate_limit import SlidingWindowLimiter

USER_ID = 42
OTHER_USER_ID = 7


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return FakeClock()


def call_at(limiter, clock, now, user_id=USER_ID):
    clock.now = now
    limiter(user_id)


def refusal_at(limiter, clock, now, user_id=USER_ID) -> str:
    clock.now = now
    with pytest.raises(ToolInputError) as exc_info:
        limiter(user_id)
    assert exc_info.value.code == "RATE_LIMITED"
    return exc_info.value.text


@pytest.mark.parametrize(
    ("now", "wait"),
    [
        (48.0, "12 segundos"),
        (47.5, "13 segundos"),
        (58.0, "2 segundos"),
        (59.0, "1 segundo"),
        (59.8, "1 segundo"),
        (59.999, "1 segundo"),
    ],
)
def test_call_over_the_limit_is_refused_with_the_wait(clock, now, wait):
    limiter = SlidingWindowLimiter(2, clock)
    call_at(limiter, clock, 0)
    call_at(limiter, clock, 10)

    assert refusal_at(limiter, clock, now) == (
        "RATE_LIMITED: Limite de 2 chamadas por minuto atingido. "
        f"Tente de novo em {wait}."
    )


def test_limit_of_one_is_written_in_the_singular(clock):
    limiter = SlidingWindowLimiter(1, clock)
    call_at(limiter, clock, 0)

    assert refusal_at(limiter, clock, 48) == (
        "RATE_LIMITED: Limite de 1 chamada por minuto atingido. "
        "Tente de novo em 12 segundos."
    )


def test_window_slides_as_each_call_completes_sixty_seconds(clock):
    limiter = SlidingWindowLimiter(2, clock)
    call_at(limiter, clock, 0)
    call_at(limiter, clock, 10)

    call_at(limiter, clock, 60)

    # Only the call made at 0 left the window: 10 and 60 still fill it.
    assert "em 10 segundos." in refusal_at(limiter, clock, 60)
    call_at(limiter, clock, 70)


def test_refused_calls_do_not_delay_the_release(clock):
    limiter = SlidingWindowLimiter(2, clock)
    call_at(limiter, clock, 0)
    call_at(limiter, clock, 0)

    for second in range(50, 60):
        refusal_at(limiter, clock, second)

    call_at(limiter, clock, 60)
    call_at(limiter, clock, 60)


def test_users_do_not_share_a_window(clock):
    limiter = SlidingWindowLimiter(1, clock)
    call_at(limiter, clock, 0)

    call_at(limiter, clock, 0, OTHER_USER_ID)

    refusal_at(limiter, clock, 0)
    refusal_at(limiter, clock, 0, OTHER_USER_ID)


class SlowLimit(int):
    """Yields to other threads while the limiter compares against it."""

    def __gt__(self, other):
        time.sleep(0.001)
        return int(self) > other


def test_concurrent_calls_admit_exactly_the_limit():
    threads = 50
    barrier = threading.Barrier(threads)
    limiter = SlidingWindowLimiter(SlowLimit(10))

    def call(_) -> bool:
        barrier.wait()
        try:
            limiter(USER_ID)
        except ToolInputError:
            return False
        return True

    with ThreadPoolExecutor(threads) as pool:
        admitted = list(pool.map(call, range(threads)))

    assert admitted.count(True) == 10
