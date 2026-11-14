"""Comparison of one flow between a base and a target period."""

from datetime import date
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.services.compare import (
    CategoryDelta,
    OthersDelta,
    compare_periods,
)

TODAY = date(2026, 10, 8)
AUGUST = (date(2026, 8, 1), date(2026, 8, 31))
SEPTEMBER = (date(2026, 9, 1), date(2026, 9, 30))


def tx(
    value: str,
    category_id: int | None = 1,
    category_name: str = "Mercado",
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


def compare(base_rows, target_rows, flow="saida", top_n=10):
    return compare_periods(
        base_rows, target_rows, AUGUST, SEPTEMBER, flow, top_n, TODAY
    )


def test_period_sides_carry_totals_days_and_unrounded_daily_average():
    comparison = compare([tx("7900.00")], [tx("8732.41")])

    base, target = comparison.base, comparison.target
    assert (base.start, base.end) == AUGUST
    assert (target.start, target.end) == SEPTEMBER
    assert (base.total, base.days) == (Decimal("7900.00"), 31)
    assert (target.total, target.days) == (Decimal("8732.41"), 30)
    assert base.daily_avg == Decimal("7900.00") / 31
    assert target.daily_avg == Decimal("8732.41") / 30
    assert comparison.delta == Decimal("832.41")
    assert comparison.has_data is True


def test_days_of_the_current_month_stop_at_today():
    october = (date(2026, 10, 1), date(2026, 10, 31))

    comparison = compare_periods(
        [tx("100.00")], [tx("80.00")], SEPTEMBER, october, "saida", 10, TODAY
    )

    assert comparison.target.days == 8
    assert comparison.target.daily_avg == Decimal("10")


def test_categories_get_status_and_sort_by_absolute_delta():
    base_rows = [
        tx("300.00", 1, "Lazer"),
        tx("210.00", 2, "Farmácia"),
        # Rows that cancel out leave the category at zero on both sides.
        tx("50.00", 4, "Estorno"),
        tx("-50.00", 4, "Estorno"),
    ]
    target_rows = [
        tx("980.00", 1, "Lazer"),
        tx("450.00", 3, "Viagem"),
    ]

    comparison = compare(base_rows, target_rows)

    assert comparison.categories == (
        CategoryDelta("Lazer", Decimal("300.00"), Decimal("980.00"), "changed"),
        CategoryDelta("Viagem", Decimal("0"), Decimal("450.00"), "new"),
        CategoryDelta("Farmácia", Decimal("210.00"), Decimal("0"), "gone"),
    )
    assert [c.delta for c in comparison.categories] == [
        Decimal("680.00"),
        Decimal("450.00"),
        Decimal("-210.00"),
    ]
    assert comparison.others is None


def test_equal_absolute_deltas_follow_the_name_order():
    base_rows = [tx("100.00", 1, "mercado"), tx("100.00", 2, "Lazer")]
    target_rows = [tx("200.00", 1, "mercado"), tx("100.00", 3, "Lázer")]

    comparison = compare(base_rows, target_rows)

    # "Lazer" goes from 100 to 0 and "mercado" from 100 to 200: both move
    # 100; "Lázer" moves 100 too and sits between them by code point.
    assert [c.name for c in comparison.categories] == [
        "Lazer",
        "Lázer",
        "mercado",
    ]


def test_same_nonzero_value_on_both_sides_is_changed_with_zero_delta():
    comparison = compare([tx("120.00")], [tx("120.00")])

    assert comparison.categories == (
        CategoryDelta(
            "Mercado", Decimal("120.00"), Decimal("120.00"), "changed"
        ),
    )
    assert comparison.categories[0].delta == Decimal("0")


def test_categories_beyond_top_n_are_summed_in_others():
    # Twelve categories, the one with id n moving by n * 10.
    base_rows = [tx("100.00", n, f"Categoria {n:02d}") for n in range(1, 13)]
    target_rows = [
        tx(str(100 + n * 10), n, f"Categoria {n:02d}") for n in range(1, 13)
    ]

    comparison = compare(base_rows, target_rows, top_n=10)

    assert [c.name for c in comparison.categories] == [
        f"Categoria {n:02d}" for n in range(12, 2, -1)
    ]
    assert comparison.others == OthersDelta(
        category_count=2, delta=Decimal("30.00")
    )


def test_only_the_requested_flow_is_compared():
    base_rows = [tx("5000.00", 9, "Salário", "entrada"), tx("100.00")]
    target_rows = [tx("5500.00", 9, "Salário", "entrada"), tx("999.00")]

    comparison = compare(base_rows, target_rows, flow="entrada")

    assert (comparison.base.total, comparison.target.total) == (
        Decimal("5000.00"),
        Decimal("5500.00"),
    )
    assert [c.name for c in comparison.categories] == ["Salário"]


def test_without_rows_of_the_flow_there_is_no_data_and_totals_are_zero():
    rows = [tx("100.00"), tx("999.00", 8, "Estranha", None)]

    comparison = compare(rows, rows, flow="investimento")

    assert comparison.has_data is False
    assert comparison.base.total == Decimal("0")
    assert comparison.target.total == Decimal("0")
    assert comparison.delta == Decimal("0")
    assert comparison.categories == ()
    assert comparison.others is None
