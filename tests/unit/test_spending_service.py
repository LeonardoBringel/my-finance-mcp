"""Totals of one flow per category, largest first, with a cut at top_n."""

from datetime import date
from decimal import Decimal

import pytest

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.services.category_totals import CategoryTotal
from my_finance_mcp.services.spending import (
    OthersTotal,
    SpendingBreakdown,
    spending_by_category,
)


def tx(
    value: str,
    category_id: int | None,
    category_name: str,
    flow: str | None = "saida",
) -> TransactionRow:
    return TransactionRow(
        id=1,
        year=2026,
        date=date(2026, 9, 10),
        value=Decimal(value),
        description=None,
        category_id=category_id,
        category_name=category_name,
        category_type=flow,
        flow=flow,
        installment_group=None,
        installment_number=None,
        installment_total=None,
    )


def repeat(count: int, value: str, category_id: int, name: str):
    return [tx(value, category_id, name) for _ in range(count)]


def test_categories_come_largest_first_with_counts_and_no_others():
    rows = [
        *repeat(13, "130.00", 2, "Mercado"),
        tx("150.22", 2, "Mercado"),
        *repeat(2, "1000.00", 1, "Moradia"),
        tx("1200.00", 1, "Moradia"),
        # Income stays out of an expense breakdown.
        tx("500.00", 3, "Salário", "entrada"),
    ]

    breakdown = spending_by_category(rows, "saida", 10)

    assert breakdown == SpendingBreakdown(
        total=Decimal("5040.22"),
        entries=(
            CategoryTotal(1, "Moradia", Decimal("3200.00"), 3),
            CategoryTotal(2, "Mercado", Decimal("1840.22"), 14),
        ),
        others=None,
    )


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        # The id and the case-sensitive name would both put Moradia first.
        (
            [tx("50.00", 1, "Moradia"), tx("50.00", 9, "mercado")],
            ["mercado", "Moradia"],
        ),
        # Same name once accents are dropped: the original name decides,
        # although the id would put Lázer first.
        (
            [tx("50.00", 2, "Lázer"), tx("50.00", 3, "Lazer")],
            ["Lazer", "Lázer"],
        ),
    ],
    ids=["case-insensitive-name", "accented-name"],
)
def test_equal_totals_follow_the_name_order_not_the_id(rows, expected):
    rows = [*rows, tx("80.00", 5, "Zoológico")]

    breakdown = spending_by_category(rows, "saida", 10)

    assert [e.name for e in breakdown.entries] == ["Zoológico", *expected]


def test_categories_beyond_top_n_are_summed_into_others():
    # Twelve categories worth 120, 110, ..., 10.
    rows = [
        tx(f"{10 * (12 - i)}.00", i, f"Categoria {i:02d}") for i in range(12)
    ]

    breakdown = spending_by_category(rows, "saida", 10)

    assert [e.key for e in breakdown.entries] == list(range(10))
    assert breakdown.others == OthersTotal(
        category_count=2, total=Decimal("30.00")
    )
    assert breakdown.total == Decimal("780.00")


def test_all_categories_fitting_in_top_n_leave_others_empty():
    rows = [tx("10.00", 1, "Mercado"), tx("20.00", 2, "Lazer")]

    breakdown = spending_by_category(rows, "saida", 2)

    assert len(breakdown.entries) == 2
    assert breakdown.others is None


def test_category_whose_rows_cancel_out_is_left_out():
    rows = [
        tx("80.00", 1, "Loja"),
        tx("-80.00", 1, "Loja"),
        tx("25.00", 2, "Mercado"),
    ]

    breakdown = spending_by_category(rows, "saida", 10)

    assert [e.name for e in breakdown.entries] == ["Mercado"]
    assert breakdown.total == Decimal("25.00")


def test_category_with_empty_name_is_shown_as_unnamed():
    rows = [tx("15.00", 7, "")]

    [entry] = spending_by_category(rows, "saida", 10).entries

    assert entry.name == "(sem nome)"


def test_flow_without_rows_has_zero_total_and_no_entries():
    rows = [tx("100.00", 1, "Mercado"), tx("999.00", 5, "Estranha", None)]

    breakdown = spending_by_category(rows, "investimento", 10)

    assert breakdown == SpendingBreakdown(
        total=Decimal(0), entries=(), others=None
    )
