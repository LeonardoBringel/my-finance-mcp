"""Search of the transactions of a period, with totals of everything matched."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.categories import CategorySelection, normalize_name
from my_finance_mcp.domain.category_types import Flow

Sort = Literal["date_desc", "date_asc", "value_desc", "value_asc"]


@dataclass(frozen=True)
class SearchFilters:
    flow: Flow
    text: str | None
    selection: CategorySelection | None
    min_value: Decimal | None  # inclusive
    max_value: Decimal | None  # inclusive


@dataclass(frozen=True)
class SearchResult:
    total_count: int  # every matched row, not only the returned ones
    total_value: Decimal
    rows: tuple[TransactionRow, ...]


# Rows of the same date or value come by id, highest first, so the order
# never depends on the order the database returned them in.
_SORT_KEYS: dict[Sort, Callable[[TransactionRow], tuple]] = {
    "date_desc": lambda row: (-row.date.toordinal(), -row.id),
    "date_asc": lambda row: (row.date, -row.id),
    "value_desc": lambda row: (-row.value, -row.id),
    "value_asc": lambda row: (row.value, -row.id),
}


def search(
    rows: Iterable[TransactionRow],
    filters: SearchFilters,
    sort: Sort,
    limit: int,
) -> SearchResult:
    """The rows that pass every filter, sorted and cut at limit.

    The text matches anywhere in the description, ignoring case and
    accents; a text with nothing to compare is no filter at all.
    """
    needle = normalize_name(filters.text) if filters.text else ""
    matched = [row for row in rows if _matches(row, filters, needle)]
    matched.sort(key=_SORT_KEYS[sort])
    return SearchResult(
        total_count=len(matched),
        total_value=sum((row.value for row in matched), Decimal(0)),
        rows=tuple(matched[:limit]),
    )


def _matches(row: TransactionRow, filters: SearchFilters, needle: str) -> bool:
    if row.flow != filters.flow:
        return False
    selection = filters.selection
    if selection is not None and not selection.includes(row.category_id):
        return False
    if filters.min_value is not None and row.value < filters.min_value:
        return False
    if filters.max_value is not None and row.value > filters.max_value:
        return False
    if needle:
        if row.description is None:
            return False
        return needle in normalize_name(row.description)
    return True
