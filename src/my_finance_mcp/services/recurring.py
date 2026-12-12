"""Expenses that repeat month after month, found by their description."""

import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.categories import CategorySelection, normalize_name
from my_finance_mcp.domain.category_types import display_name
from my_finance_mcp.domain.text import description_key

# Monthly totals whose population deviation stays within 5% of their mean
# are shown as a fixed amount, such as rent or a subscription.
_FIXED_MAX_VARIATION = Decimal("0.05")
# Days past the typical day before a missing payment is hinted as overdue.
_OVERDUE_GRACE_DAYS = 5

Month = tuple[int, int]


@dataclass(frozen=True)
class RecurringItem:
    key: str  # the trimmed original description
    category: str  # name to show, from the latest occurrence in the window
    months_seen: int
    avg: Decimal
    min: Decimal
    max: Decimal
    last: Decimal  # total of the latest window month it appeared in
    fixed: bool
    typical_day: int
    paid_this_month: bool
    overdue_hint: bool


@dataclass(frozen=True)
class RecurringReport:
    items: tuple[RecurringItem, ...]  # every recurring description, sorted
    estimate: Decimal  # sum of the averages of every item
    has_data: bool  # some expense row of the selection fell in the window


@dataclass
class _Group:
    latest: TransactionRow
    totals: dict[Month, Decimal] = field(default_factory=dict)
    days: list[int] = field(default_factory=list)


def _may_recur(
    row: TransactionRow, selection: CategorySelection | None
) -> bool:
    """Whether the row is an expense that can repeat every month.

    Installments are left out: they already have their own schedule and
    would otherwise look like monthly bills.
    """
    if row.flow != "saida" or row.installment_group is not None:
        return False
    if row.description is None or not row.description.strip():
        return False
    return selection is None or selection.includes(row.category_id)


def detect_recurring(
    rows: Iterable[TransactionRow],
    window: Sequence[Month],
    today: date,
    min_months: int,
    selection: CategorySelection | None,
) -> RecurringReport:
    """Descriptions seen in at least min_months distinct months of the window.

    Args:
        rows: The window rows plus the rows of the current month.
        window: The closed months analyzed, oldest first.
        today: Rows of the current month up to today tell what is paid.
        min_months: Distinct window months a description must appear in.
        selection: Categories to keep; None keeps every category.

    Returns:
        Every recurring description, largest average first, and the sum of
        their averages.
    """
    window_months = set(window)
    current = (today.year, today.month)
    groups: dict[str, _Group] = {}
    paid: set[str] = set()
    for row in rows:
        if not _may_recur(row, selection):
            continue
        key = description_key(row.description)
        month = (row.date.year, row.date.month)
        if month == current:
            if row.date <= today:
                paid.add(key)
            continue
        if month not in window_months:
            continue
        group = groups.setdefault(key, _Group(latest=row))
        group.totals[month] = group.totals.get(month, Decimal(0)) + row.value
        group.days.append(row.date.day)
        latest = group.latest
        if (row.date, row.id) > (latest.date, latest.id):
            group.latest = row

    items = [
        _item(key, group, key in paid, today)
        for key, group in groups.items()
        if len(group.totals) >= min_months
    ]
    items.sort(key=lambda item: (-item.avg, normalize_name(item.key), item.key))
    return RecurringReport(
        items=tuple(items),
        estimate=sum((item.avg for item in items), Decimal(0)),
        has_data=bool(groups),
    )


def _item(key: str, group: _Group, paid: bool, today: date) -> RecurringItem:
    """Statistics of one recurring description over its window months."""
    totals = [group.totals[month] for month in sorted(group.totals)]
    avg = sum(totals, Decimal(0)) / len(totals)
    fixed = avg == 0 or statistics.pstdev(totals) / avg <= _FIXED_MAX_VARIATION
    typical_day = statistics.median_low(group.days)
    return RecurringItem(
        key=key,
        category=display_name(group.latest.category_name),
        months_seen=len(totals),
        avg=avg,
        min=min(totals),
        max=max(totals),
        last=totals[-1],
        fixed=fixed,
        typical_day=typical_day,
        paid_this_month=paid,
        overdue_hint=not paid and today.day > typical_day + _OVERDUE_GRACE_DAYS,
    )
