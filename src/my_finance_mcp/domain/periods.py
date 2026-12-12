"""Period rules shared by every tool that receives a date range."""

from calendar import monthrange
from datetime import date

from my_finance_mcp.domain.errors import ToolInputError
from my_finance_mcp.server.schemas.envelope import WarningCode

MAX_PERIOD_MONTHS = 36


def months_touched(start: date, end: date) -> int:
    """Distinct calendar months the period touches, both ends included."""
    return (end.year - start.year) * 12 + end.month - start.month + 1


def years_touched(start: date, end: date) -> list[int]:
    return list(range(start.year, end.year + 1))


def validate_period(start: date, end: date, prefix: str = "") -> None:
    """Reject reversed or too long periods.

    The prefix names the arguments of tools that take more than one period,
    such as base_start_date and target_start_date.
    """
    p = prefix
    if start > end:
        raise ToolInputError(
            "INVALID_PERIOD",
            f"{p}start_date ({start}) é posterior a {p}end_date ({end}).",
        )
    months = months_touched(start, end)
    if months > MAX_PERIOD_MONTHS:
        raise ToolInputError(
            "PERIOD_TOO_LONG",
            f"O período de {p}start_date a {p}end_date toca {months} meses; "
            f"o máximo é {MAX_PERIOD_MONTHS}.",
            f"Divida a consulta em períodos de até {MAX_PERIOD_MONTHS} meses.",
        )


def days_considered(start: date, end: date, today: date) -> int:
    """Days that already happened, or the whole period if it is all future."""
    last = end if start > today else min(end, today)
    return (last - start).days + 1


def period_warnings(
    start: date, end: date, today: date
) -> tuple[WarningCode, ...]:
    warnings: list[WarningCode] = []
    current_month = (today.year, today.month)
    if (start.year, start.month) <= current_month <= (end.year, end.month):
        warnings.append("PARTIAL_PERIOD")
    if end > today:
        warnings.append("INCLUDES_FUTURE")
    return tuple(warnings)


def month_bounds(year: int, month: int) -> tuple[date, date]:
    """First and last day of the month."""
    return date(year, month, 1), date(year, month, monthrange(year, month)[1])


def month_window(
    months: int, end_year: int, end_month: int
) -> list[tuple[int, int]]:
    """Consecutive months ending at (end_year, end_month), oldest first."""
    last = end_year * 12 + end_month - 1
    return [
        (index // 12, index % 12 + 1)
        for index in range(last - months + 1, last + 1)
    ]


def add_months(month: tuple[int, int], delta: int) -> tuple[int, int]:
    """The (year, month) that is delta months away, negative going back."""
    index = month[0] * 12 + month[1] - 1 + delta
    return index // 12, index % 12 + 1


def history_months(first: date | None, reference: tuple[int, int]) -> int:
    """Calendar months from the first transaction to the month before reference.

    The month of the first transaction counts in full, even if it started late
    in the month. No transaction, or a first one in the reference month or
    later, means no history.
    """
    if first is None:
        return 0
    months = (reference[0] - first.year) * 12 + reference[1] - first.month
    return max(months, 0)


def periods_overlap(
    a_start: date, a_end: date, b_start: date, b_end: date
) -> bool:
    """Whether the two periods share at least one day."""
    return a_start <= b_end and b_start <= a_end
