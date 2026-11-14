"""Monthly series of the dashboard totals and of single categories."""

import statistics
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.category_types import Flow


@dataclass(frozen=True)
class MonthTotals:
    month: tuple[int, int]
    entradas: Decimal
    saidas: Decimal
    investimentos: Decimal
    # Sum of the balances from January of the same year up to this month.
    saldo_acumulado_ano: Decimal
    partial: bool  # the month of today
    future: bool  # after the month of today

    @property
    def saldo(self) -> Decimal:
        # Investments are a separate total and never reduce the balance.
        return self.entradas - self.saidas


def monthly_totals(
    rows: Iterable[TransactionRow],
    window: Sequence[tuple[int, int]],
    today: date,
) -> list[MonthTotals]:
    """Totals of each month of the window, in the window's order.

    The year-to-date balance restarts every January, so the rows must start on
    January 1st of the first year in the window, even before the window
    itself. Rows without a known flow stay out of every total.
    """
    totals: defaultdict[tuple[int, int, Flow], Decimal] = defaultdict(Decimal)
    for row in rows:
        if row.flow is not None:
            totals[(row.date.year, row.date.month, row.flow)] += row.value

    def balance(year: int, month: int) -> Decimal:
        return totals[(year, month, "entrada")] - totals[(year, month, "saida")]

    current = (today.year, today.month)
    return [
        MonthTotals(
            month=(year, month),
            entradas=totals[(year, month, "entrada")],
            saidas=totals[(year, month, "saida")],
            investimentos=totals[(year, month, "investimento")],
            saldo_acumulado_ano=sum(
                (balance(year, m) for m in range(1, month + 1)), Decimal(0)
            ),
            partial=(year, month) == current,
            future=(year, month) > current,
        )
        for year, month in window
    ]


Month = tuple[int, int]


@dataclass(frozen=True)
class SeriesTarget:
    key: int | None  # the category id; None selects rows without a category
    name: str
    # None for a category of an unknown type, whose rows count in no total.
    flow: Flow | None


@dataclass(frozen=True)
class CategorySeries:
    key: int | None
    name: str
    flow: Flow | None
    points: list[tuple[Month, Decimal]]


def category_series(
    rows: Iterable[TransactionRow],
    window: Sequence[Month],
    categories: Sequence[SeriesTarget],
) -> list[CategorySeries]:
    """One series per target, in the given order, with every window month.

    Rows without a known flow are never summed, so a target of an unknown
    type gets only zeros.
    """
    totals: defaultdict[tuple[int, int, int | None, Flow], Decimal] = (
        defaultdict(Decimal)
    )
    for row in rows:
        if row.flow is not None:
            key = (row.date.year, row.date.month, row.category_id, row.flow)
            totals[key] += row.value

    def total(month: Month, target: SeriesTarget) -> Decimal:
        return totals.get((*month, target.key, target.flow), Decimal(0))

    return [
        CategorySeries(
            key=target.key,
            name=target.name,
            flow=target.flow,
            points=[(month, total(month, target)) for month in window],
        )
        for target in categories
    ]


@dataclass(frozen=True)
class SeriesStats:
    avg: Decimal
    median: Decimal
    min: tuple[Month, Decimal]
    max: tuple[Month, Decimal]


def series_stats(
    points: Sequence[tuple[Month, Decimal, bool]],
) -> SeriesStats | None:
    """Statistics of the closed months; None when no month is closed.

    The flag of each point tells whether its month is closed: the month of
    today is still running and later months have not happened, so both
    would pull the statistics down. Ties of min and max go to the oldest
    month.
    """
    closed = [(month, value) for month, value, is_closed in points if is_closed]
    if not closed:
        return None
    values = [value for _, value in closed]
    return SeriesStats(
        avg=sum(values, Decimal(0)) / len(values),
        median=statistics.median(values),
        min=min(closed, key=lambda point: (point[1], point[0])),
        max=min(closed, key=lambda point: (-point[1], point[0])),
    )
