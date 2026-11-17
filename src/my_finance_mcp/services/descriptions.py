"""Totals of one flow grouped by description, largest first, for a period."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.categories import CategorySelection, normalize_name
from my_finance_mcp.domain.category_types import Flow, display_name
from my_finance_mcp.domain.text import description_key


@dataclass(frozen=True)
class DescriptionTotal:
    key: str  # the trimmed original description, or the no-description label
    categories: tuple[str, ...]  # names to show, once each, in name order
    total: Decimal
    count: int
    last_date: date


@dataclass(frozen=True)
class DescriptionOthers:
    description_count: int
    total: Decimal


@dataclass(frozen=True)
class DescriptionRanking:
    total: Decimal  # every row of the flow and the selection
    entries: tuple[DescriptionTotal, ...]
    # The descriptions past top_n, summed; None when every description fits.
    others: DescriptionOthers | None
    has_data: bool  # some row of the flow passed the category filter


@dataclass
class _Group:
    categories: set[str]
    total: Decimal
    count: int
    last_date: date


def top_descriptions(
    rows: Iterable[TransactionRow],
    flow: Flow,
    selection: CategorySelection | None,
    top_n: int,
) -> DescriptionRanking:
    """The top_n descriptions with the largest totals and the rest summed.

    Descriptions group by their original text without outer spaces, case
    and accents kept, as the my-finance dashboard groups them.
    """
    groups: dict[str, _Group] = {}
    for row in rows:
        if row.flow != flow:
            continue
        if selection is not None and not selection.includes(row.category_id):
            continue
        key = description_key(row.description)
        name = display_name(row.category_name)
        group = groups.get(key)
        if group is None:
            groups[key] = _Group({name}, row.value, 1, row.date)
        else:
            group.categories.add(name)
            group.total += row.value
            group.count += 1
            group.last_date = max(group.last_date, row.date)

    entries = [
        DescriptionTotal(
            key=key,
            categories=tuple(
                sorted(group.categories, key=lambda n: (normalize_name(n), n))
            ),
            total=group.total,
            count=group.count,
            last_date=group.last_date,
        )
        for key, group in groups.items()
    ]
    entries.sort(key=lambda e: (-e.total, normalize_name(e.key), e.key))
    shown, rest = entries[:top_n], entries[top_n:]
    others = (
        DescriptionOthers(
            description_count=len(rest),
            total=sum((entry.total for entry in rest), Decimal(0)),
        )
        if rest
        else None
    )
    return DescriptionRanking(
        total=sum((entry.total for entry in entries), Decimal(0)),
        entries=tuple(shown),
        others=others,
        has_data=bool(groups),
    )
