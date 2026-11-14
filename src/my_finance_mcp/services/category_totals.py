"""Totals of one flow grouped by category, shared by the aggregate tools."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.categories import normalize_name
from my_finance_mcp.domain.category_types import Flow, display_name


@dataclass(frozen=True)
class CategoryTotal:
    key: int | None  # the category id; None groups rows without a category
    name: str  # already the name to show
    total: Decimal
    count: int


def totals_by_category(
    rows: Iterable[TransactionRow], flow: Flow
) -> dict[int | None, CategoryTotal]:
    """Sum and count of the rows of one flow, per category.

    Grouping by id keeps apart two categories whose names only differ by
    accents, since my-finance treats them as distinct categories.
    """
    totals: dict[int | None, CategoryTotal] = {}
    for row in rows:
        if row.flow != flow:
            continue
        current = totals.get(row.category_id)
        if current is None:
            totals[row.category_id] = CategoryTotal(
                key=row.category_id,
                name=display_name(row.category_name),
                total=row.value,
                count=1,
            )
        else:
            totals[row.category_id] = replace(
                current,
                total=current.total + row.value,
                count=current.count + 1,
            )
    return totals


def name_order(total: CategoryTotal) -> tuple[str, str, int]:
    """Sort key that breaks ties between equal amounts by name.

    The original name and the id settle names that only differ by case or
    accents, so the order never depends on the input order. Rows without a
    category take -1 only so the key stays comparable.
    """
    key = -1 if total.key is None else total.key
    return (normalize_name(total.name), total.name, key)
