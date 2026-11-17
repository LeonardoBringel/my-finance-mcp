"""Purchases in installments that still have installments to come."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.categories import normalize_name
from my_finance_mcp.domain.category_types import display_name
from my_finance_mcp.domain.periods import month_window
from my_finance_mcp.domain.text import description_key

Month = tuple[int, int]  # (year, month)


@dataclass(frozen=True)
class InstallmentGroup:
    group_id: str  # only breaks ties; never leaves the server
    description: str | None  # original text, from the reference installment
    category: str  # name to show
    installment_value: Decimal
    installment_total: int
    remaining_count: int  # installments after the current month
    remaining_total: Decimal
    last_month: Month  # month of the latest installment

    @property
    def current_installment(self) -> int:
        """Installments already due; 0 when the first one is next month."""
        return self.installment_total - self.remaining_count


@dataclass(frozen=True)
class MonthLoad:
    month: Month
    total: Decimal
    group_count: int  # distinct purchases with an installment that month


@dataclass(frozen=True)
class InstallmentsOverview:
    remaining_total: Decimal  # every group, not only the ones shown
    groups: tuple[InstallmentGroup, ...]  # all of them, in display order
    schedule: tuple[MonthLoad, ...]  # the months after today, empty included


def _month(day: date) -> Month:
    return (day.year, day.month)


def _reference_key(row: TransactionRow) -> tuple:
    # Lowest installment number first, rows without one last.
    number = row.installment_number
    return (number is None, number or 0, row.date, row.id)


def installments_overview(
    rows: Iterable[TransactionRow], today: date, horizon_months: int
) -> InstallmentsOverview:
    """Groups with an installment after the current month, largest first.

    Like my-finance, an installment of the current month is already due.
    Only expenses count: my-finance creates installments only for them.
    """
    current = _month(today)
    by_group: dict[str, list[TransactionRow]] = {}
    for row in rows:
        if row.flow == "saida" and row.installment_group is not None:
            by_group.setdefault(row.installment_group, []).append(row)

    groups: list[InstallmentGroup] = []
    future: list[tuple[str, TransactionRow]] = []
    for group_id, members in by_group.items():
        ahead = [row for row in members if _month(row.date) > current]
        if not ahead:
            continue
        future.extend((group_id, row) for row in ahead)
        reference = min(members, key=_reference_key)
        groups.append(
            InstallmentGroup(
                group_id=group_id,
                description=reference.description,
                category=display_name(reference.category_name),
                installment_value=reference.value,
                # Legacy rows may lack the total; the group size stands in.
                installment_total=(
                    reference.installment_total
                    if reference.installment_total is not None
                    else len(members)
                ),
                remaining_count=len(ahead),
                remaining_total=sum((row.value for row in ahead), Decimal(0)),
                last_month=max(_month(row.date) for row in members),
            )
        )
    groups.sort(
        key=lambda g: (
            -g.remaining_total,
            normalize_name(description_key(g.description)),
            g.last_month,
            g.group_id,
        )
    )

    end = today.year * 12 + today.month - 1 + horizon_months
    schedule = []
    for month in month_window(horizon_months, end // 12, end % 12 + 1):
        due = [(gid, row) for gid, row in future if _month(row.date) == month]
        schedule.append(
            MonthLoad(
                month=month,
                total=sum((row.value for _, row in due), Decimal(0)),
                group_count=len({gid for gid, _ in due}),
            )
        )

    return InstallmentsOverview(
        remaining_total=sum((g.remaining_total for g in groups), Decimal(0)),
        groups=tuple(groups),
        schedule=tuple(schedule),
    )
