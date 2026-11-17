"""Purchases in installments that still have installments to come."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.services.installments import (
    InstallmentGroup,
    InstallmentsOverview,
    MonthLoad,
    installments_overview,
)

TODAY = date(2026, 10, 8)


def tx(
    group: str | None,
    day: date,
    value: str,
    number: int | None,
    total: int | None,
    description: str | None = "Compra",
    category_name: str = "Eletrônicos",
    flow: str | None = "saida",
    row_id: int = 1,
    category_type: str | None = None,
) -> TransactionRow:
    return TransactionRow(
        id=row_id,
        year=day.year,
        date=day,
        value=Decimal(value),
        description=description,
        category_id=None if category_name == "(sem categoria)" else 1,
        category_name=category_name,
        category_type=category_type or flow,
        flow=flow,
        installment_group=group,
        installment_number=number,
        installment_total=total,
    )


def plan(
    group: str,
    description: str,
    value: str,
    first: tuple[int, int],
    count: int,
    **kwargs,
) -> list[TransactionRow]:
    """One installment a month from the first, numbered 1 to count."""
    year, month = first
    rows = []
    for offset in range(count):
        index = year * 12 + month - 1 + offset
        rows.append(
            tx(
                group,
                date(index // 12, index % 12 + 1, 5),
                value,
                offset + 1,
                count,
                description=description,
                row_id=offset + 1,
                **kwargs,
            )
        )
    return rows


def notebook_and_fridge() -> list[TransactionRow]:
    return [
        *plan("g-fridge", "Geladeira", "199.99", (2026, 3), 10),
        *plan("g-notebook", "Notebook", "833.33", (2026, 10), 3),
    ]


def test_notebook_comes_before_fridge_with_remaining_totals_and_schedule():
    overview = installments_overview(notebook_and_fridge(), TODAY, 3)

    assert overview == InstallmentsOverview(
        remaining_total=Decimal("2066.64"),
        groups=(
            InstallmentGroup(
                group_id="g-notebook",
                description="Notebook",
                category="Eletrônicos",
                installment_value=Decimal("833.33"),
                installment_total=3,
                remaining_count=2,
                remaining_total=Decimal("1666.66"),
                last_month=(2026, 12),
            ),
            InstallmentGroup(
                group_id="g-fridge",
                description="Geladeira",
                category="Eletrônicos",
                installment_value=Decimal("199.99"),
                installment_total=10,
                remaining_count=2,
                remaining_total=Decimal("399.98"),
                last_month=(2026, 12),
            ),
        ),
        schedule=(
            MonthLoad((2026, 11), Decimal("1033.32"), 2),
            MonthLoad((2026, 12), Decimal("1033.32"), 2),
            MonthLoad((2027, 1), Decimal(0), 0),
        ),
    )
    assert [g.current_installment for g in overview.groups] == [1, 8]


def test_installment_of_the_current_month_is_not_future():
    rows = [
        # Ends this month, late in the month: nothing left to pay.
        *plan("g-done", "Sofá", "100.00", (2026, 8), 3),
        tx("g-late", date(2026, 10, 31), "50.00", 2, 2, "Tênis"),
        tx("g-late", date(2026, 9, 30), "50.00", 1, 2, "Tênis"),
        *plan("g-open", "Mesa", "70.00", (2026, 10), 2),
    ]

    overview = installments_overview(rows, TODAY, 2)

    assert [g.group_id for g in overview.groups] == ["g-open"]
    [group] = overview.groups
    assert (group.remaining_count, group.remaining_total) == (
        1,
        Decimal("70.00"),
    )
    assert overview.remaining_total == Decimal("70.00")


def test_purchase_starting_next_month_is_at_installment_zero():
    rows = plan("g-tv", "TV", "300.00", (2026, 11), 4)

    [group] = installments_overview(rows, TODAY, 12).groups

    assert group.current_installment == 0
    assert group.remaining_count == group.installment_total == 4


def test_reference_installment_is_the_lowest_number_whatever_the_order():
    rows = [
        tx("g", date(2026, 11, 5), "60.00", 2, 2, "Fone parcela 2", row_id=2),
        tx("g", date(2026, 10, 5), "50.00", 1, 2, "Fone parcela 1", row_id=1),
    ]

    [group] = installments_overview(rows, TODAY, 12).groups

    assert group.description == "Fone parcela 1"
    assert group.installment_value == Decimal("50.00")
    assert group.installment_total == 2
    assert group.current_installment == 1


def test_category_comes_from_the_reference_installment():
    # The reference is neither the first nor the last row of the group.
    rows = [
        tx("g", date(2026, 11, 5), "50.00", 2, 3, category_name="Casa"),
        tx("g", date(2026, 10, 5), "50.00", 1, 3, category_name="Eletrônicos"),
        tx("g", date(2026, 12, 5), "50.00", 3, 3, category_name="Lazer"),
    ]

    [group] = installments_overview(rows, TODAY, 12).groups

    assert group.category == "Eletrônicos"


def test_reference_without_numbers_is_the_earliest_then_the_lowest_id():
    rows = [
        tx("g", date(2026, 11, 5), "10.00", None, None, "Mais tarde", row_id=1),
        tx("g", date(2026, 10, 5), "20.00", None, None, "Id maior", row_id=9),
        tx("g", date(2026, 10, 5), "30.00", None, None, "Id menor", row_id=3),
    ]

    [group] = installments_overview(rows, TODAY, 12).groups

    assert group.description == "Id menor"
    assert group.installment_value == Decimal("30.00")


def test_numbered_installment_wins_over_one_without_number():
    rows = [
        tx("g", date(2026, 10, 1), "10.00", None, 3, "Sem número", row_id=1),
        tx("g", date(2026, 11, 5), "20.00", 2, 3, "Número 2", row_id=2),
    ]

    [group] = installments_overview(rows, TODAY, 12).groups

    assert group.description == "Número 2"


def test_missing_installment_total_counts_the_rows_of_the_group():
    rows = [
        replace(row, installment_total=None)
        for row in plan("g", "Cadeira", "40.00", (2026, 9), 5)
    ]

    [group] = installments_overview(rows, TODAY, 12).groups

    assert group.installment_total == 5
    assert group.remaining_count == 3
    assert group.current_installment == 2


def test_only_expense_rows_count_including_uncategorized():
    rows = [
        *plan("g-in", "Salário", "100.00", (2026, 11), 2, flow="entrada"),
        *plan("g-inv", "CDB", "100.00", (2026, 11), 2, flow="investimento"),
        *plan("g-unknown", "Estranha", "100.00", (2026, 11), 2, flow=None),
        *plan(
            "g-none",
            "Sem categoria",
            "10.00",
            (2026, 11),
            2,
            category_name="(sem categoria)",
        ),
        # A "both" category reaches the service already as an expense.
        *plan(
            "g-both",
            "Ambos",
            "20.00",
            (2026, 11),
            2,
            category_name="Casa",
            category_type="ambos",
        ),
    ]

    overview = installments_overview(rows, TODAY, 12)

    assert [(g.group_id, g.category) for g in overview.groups] == [
        ("g-both", "Casa"),
        ("g-none", "(sem categoria)"),
    ]
    assert overview.remaining_total == Decimal("60.00")


def test_unnamed_category_gets_its_label():
    rows = plan("g", "Cadeira", "40.00", (2026, 11), 2, category_name="")

    [group] = installments_overview(rows, TODAY, 12).groups

    assert group.category == "(sem nome)"


def test_installments_after_the_horizon_count_but_stay_out_of_schedule():
    rows = plan("g", "Carro", "1000.00", (2026, 11), 6)

    overview = installments_overview(rows, TODAY, 2)

    [group] = overview.groups
    assert group.remaining_count == 6
    assert group.remaining_total == Decimal("6000.00")
    assert group.last_month == (2027, 4)
    assert overview.schedule == (
        MonthLoad((2026, 11), Decimal("1000.00"), 1),
        MonthLoad((2026, 12), Decimal("1000.00"), 1),
    )


def test_schedule_crosses_the_year_from_december():
    rows = plan("g", "Carro", "1000.00", (2027, 2), 1)

    overview = installments_overview(rows, date(2026, 12, 15), 2)

    assert overview.schedule == (
        MonthLoad((2027, 1), Decimal(0), 0),
        MonthLoad((2027, 2), Decimal("1000.00"), 1),
    )


def test_schedule_counts_distinct_groups_per_month():
    rows = [
        tx("g", date(2026, 11, 1), "10.00", 1, 2, "Duas no mês", row_id=1),
        tx("g", date(2026, 11, 20), "10.00", 2, 2, "Duas no mês", row_id=2),
    ]

    overview = installments_overview(rows, TODAY, 1)

    assert overview.schedule == (MonthLoad((2026, 11), Decimal("20.00"), 1),)


def test_equal_remaining_totals_follow_description_then_last_month_then_id():
    rows = [
        # Code point order puts "Zebra" before "água"; normalized, it is last.
        *plan("g-1", "Zebra", "10.00", (2026, 11), 2),
        *plan("g-2", "água", "10.00", (2026, 11), 2),
        # Same normalized description as g-2, ends later.
        tx("g-3", date(2026, 11, 5), "10.00", 1, 3, "Agua", row_id=3),
        tx("g-3", date(2027, 3, 5), "10.00", 3, 3, "Agua", row_id=4),
        # Same description and last month as g-2, larger group id.
        *plan("g-4", "agua", "10.00", (2026, 11), 2),
        # Same as g-4 but a smaller group id.
        *plan("g-0", "agua", "10.00", (2026, 11), 2),
    ]

    overview = installments_overview(rows, TODAY, 12)

    assert [g.group_id for g in overview.groups] == [
        "g-0",
        "g-2",
        "g-4",
        "g-3",
        "g-1",
    ]


def test_no_future_installment_has_no_groups_and_a_zeroed_schedule():
    rows = plan("g", "Sofá", "100.00", (2026, 8), 3)

    overview = installments_overview(rows, TODAY, 2)

    assert overview == InstallmentsOverview(
        remaining_total=Decimal(0),
        groups=(),
        schedule=(
            MonthLoad((2026, 11), Decimal(0), 0),
            MonthLoad((2026, 12), Decimal(0), 0),
        ),
    )
