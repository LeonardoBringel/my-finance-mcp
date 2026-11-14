"""Totals of one flow grouped by category id."""

from datetime import date
from decimal import Decimal

import pytest

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.services.category_totals import (
    CategoryTotal,
    name_order,
    totals_by_category,
)


def tx(
    value: str,
    category_id: int | None,
    category_name: str,
    category_type: str | None,
    flow: str | None,
) -> TransactionRow:
    return TransactionRow(
        id=1,
        year=2026,
        date=date(2026, 9, 10),
        value=Decimal(value),
        description=None,
        category_id=category_id,
        category_name=category_name,
        category_type=category_type,
        flow=flow,
        installment_group=None,
        installment_number=None,
        installment_total=None,
    )


def uncategorized(value: str) -> TransactionRow:
    # The repository labels a row without category and counts it as expense.
    return tx(value, None, "(sem categoria)", None, "saida")


MIXED_FLOWS = [
    tx("10.005", 1, "Mercado", "saida", "saida"),
    tx("10.005", 1, "Mercado", "saida", "saida"),
    # A "both" category counts as an expense.
    tx("50.00", 2, "Lazer", "ambos", "saida"),
    uncategorized("20.00"),
    uncategorized("5.50"),
    tx("5000.00", 3, "Salário", "entrada", "entrada"),
    tx("300.00", 4, "Tesouro", "investimento", "investimento"),
    tx("999.00", 5, "Estranha", "xpto", None),
]


def test_expenses_group_expense_both_and_uncategorized_rows():
    totals = totals_by_category(MIXED_FLOWS, "saida")

    assert totals == {
        1: CategoryTotal(1, "Mercado", Decimal("20.010"), 2),
        2: CategoryTotal(2, "Lazer", Decimal("50.00"), 1),
        None: CategoryTotal(None, "(sem categoria)", Decimal("25.50"), 2),
    }


@pytest.mark.parametrize(
    ("flow", "expected"),
    [
        ("entrada", {3: CategoryTotal(3, "Salário", Decimal("5000.00"), 1)}),
        (
            "investimento",
            {4: CategoryTotal(4, "Tesouro", Decimal("300.00"), 1)},
        ),
    ],
)
def test_other_flows_take_only_their_rows_and_never_uncategorized(
    flow, expected
):
    totals = totals_by_category(MIXED_FLOWS, flow)

    assert totals == expected
    assert None not in totals


def test_flow_without_rows_has_no_totals():
    rows = [tx("999.00", 5, "Estranha", "xpto", None), uncategorized("1.00")]

    assert totals_by_category(rows, "entrada") == {}


def test_names_that_differ_only_by_accent_stay_separate_by_id():
    rows = [
        tx("100.00", 1, "Lazer", "saida", "saida"),
        tx("40.00", 2, "Lázer", "saida", "saida"),
        tx("60.00", 1, "Lazer", "saida", "saida"),
    ]

    assert totals_by_category(rows, "saida") == {
        1: CategoryTotal(1, "Lazer", Decimal("160.00"), 2),
        2: CategoryTotal(2, "Lázer", Decimal("40.00"), 1),
    }


def test_category_with_empty_name_is_shown_as_unnamed():
    rows = [tx("15.00", 7, "", "saida", "saida")]

    assert totals_by_category(rows, "saida") == {
        7: CategoryTotal(7, "(sem nome)", Decimal("15.00"), 1),
    }


def test_name_order_uses_normalized_then_original_name_then_id():
    entries = [
        CategoryTotal(9, "Mercado", Decimal("1"), 1),
        CategoryTotal(4, "lazer", Decimal("1"), 1),
        CategoryTotal(3, "Lazer", Decimal("1"), 1),
        CategoryTotal(2, "Lázer", Decimal("1"), 1),
        CategoryTotal(1, "Lazer", Decimal("1"), 1),
    ]

    ordered = sorted(entries, key=name_order)

    # All spellings normalize to "lazer" and stay before "mercado"; among
    # them "Lazer" < "Lázer" < "lazer" by code point, and the two "Lazer"
    # follow their ids.
    assert [(e.name, e.key) for e in ordered] == [
        ("Lazer", 1),
        ("Lazer", 3),
        ("Lázer", 2),
        ("lazer", 4),
        ("Mercado", 9),
    ]


def test_name_order_gives_uncategorized_a_comparable_key():
    total = CategoryTotal(None, "(sem categoria)", Decimal("1"), 1)

    assert name_order(total) == ("(sem categoria)", "(sem categoria)", -1)
