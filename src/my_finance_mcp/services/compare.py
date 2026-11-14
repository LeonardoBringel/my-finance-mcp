"""Comparison of one flow between a base and a target period, by category."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.category_types import Flow
from my_finance_mcp.domain.periods import days_considered
from my_finance_mcp.services.category_totals import (
    CategoryTotal,
    name_order,
    totals_by_category,
)

Status = Literal["new", "gone", "changed"]


@dataclass(frozen=True)
class PeriodSide:
    start: date
    end: date
    total: Decimal
    days: int

    @property
    def daily_avg(self) -> Decimal:
        return self.total / self.days


@dataclass(frozen=True)
class CategoryDelta:
    name: str
    base: Decimal
    target: Decimal
    status: Status

    @property
    def delta(self) -> Decimal:
        return self.target - self.base


@dataclass(frozen=True)
class OthersDelta:
    category_count: int
    delta: Decimal


@dataclass(frozen=True)
class Comparison:
    base: PeriodSide
    target: PeriodSide
    categories: tuple[CategoryDelta, ...]
    others: OthersDelta | None
    has_data: bool

    @property
    def delta(self) -> Decimal:
        return self.target.total - self.base.total


def _status(base: Decimal, target: Decimal) -> Status:
    if base == 0:
        return "new"
    if target == 0:
        return "gone"
    return "changed"


def compare_periods(
    base_rows: Iterable[TransactionRow],
    target_rows: Iterable[TransactionRow],
    base: tuple[date, date],
    target: tuple[date, date],
    flow: Flow,
    top_n: int,
    today: date,
) -> Comparison:
    """Totals of both periods and the categories ordered by how much moved.

    Rows are already limited to each period. A category zero on both sides
    is left out; the rest go by largest absolute delta, ties by name.
    """
    base_totals = totals_by_category(base_rows, flow)
    target_totals = totals_by_category(target_rows, flow)
    ranked: list[tuple[CategoryTotal, CategoryDelta]] = []
    for key in base_totals.keys() | target_totals.keys():
        base_total = base_totals.get(key)
        target_total = target_totals.get(key)
        before = base_total.total if base_total else Decimal(0)
        after = target_total.total if target_total else Decimal(0)
        if before == 0 and after == 0:
            continue
        # Either side names the category; both carry the same id and name.
        named = base_total or target_total
        status = _status(before, after)
        ranked.append((named, CategoryDelta(named.name, before, after, status)))
    ranked.sort(key=lambda item: (-abs(item[1].delta), name_order(item[0])))
    deltas = [delta for _, delta in ranked]
    rest = deltas[top_n:]
    others = (
        OthersDelta(len(rest), sum((d.delta for d in rest), Decimal(0)))
        if rest
        else None
    )
    return Comparison(
        base=_side(base, base_totals.values(), today),
        target=_side(target, target_totals.values(), today),
        categories=tuple(deltas[:top_n]),
        others=others,
        has_data=bool(base_totals or target_totals),
    )


def _side(
    period: tuple[date, date], totals: Iterable[CategoryTotal], today: date
) -> PeriodSide:
    start, end = period
    return PeriodSide(
        start=start,
        end=end,
        total=sum((t.total for t in totals), Decimal(0)),
        days=days_considered(start, end, today),
    )
