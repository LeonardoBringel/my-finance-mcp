"""Totals of one flow per category, largest first, for a period."""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.category_types import Flow
from my_finance_mcp.services.category_totals import (
    CategoryTotal,
    name_order,
    totals_by_category,
)


@dataclass(frozen=True)
class OthersTotal:
    category_count: int
    total: Decimal


@dataclass(frozen=True)
class SpendingBreakdown:
    total: Decimal
    entries: tuple[CategoryTotal, ...]
    # The categories past top_n, summed; None when every category fits.
    others: OthersTotal | None


def spending_by_category(
    rows: Iterable[TransactionRow], flow: Flow, top_n: int
) -> SpendingBreakdown:
    """The top_n largest categories of a flow and the rest summed.

    A category whose rows cancel out has nothing to show and is left out.
    """
    totals = [
        total
        for total in totals_by_category(rows, flow).values()
        if total.total != 0
    ]
    totals.sort(key=lambda total: (-total.total, name_order(total)))
    shown, rest = totals[:top_n], totals[top_n:]
    others = (
        OthersTotal(
            category_count=len(rest),
            total=sum((total.total for total in rest), Decimal(0)),
        )
        if rest
        else None
    )
    return SpendingBreakdown(
        total=sum((total.total for total in totals), Decimal(0)),
        entries=tuple(shown),
        others=others,
    )
