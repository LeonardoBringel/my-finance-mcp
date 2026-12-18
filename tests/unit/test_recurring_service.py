"""Monthly recurring expenses found by their description."""

from datetime import date
from decimal import Decimal

import pytest

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.categories import CategorySelection
from my_finance_mcp.services.recurring import (
    RecurringItem,
    RecurringReport,
    detect_recurring,
)

TODAY = date(2026, 10, 8)
# The six closed months before October 2026.
WINDOW = [(2026, m) for m in range(4, 10)]

NAMES = {
    1: "Moradia",
    2: "Contas",
    3: "Saúde",
    4: "Assinaturas",
    5: "Salário",
    6: "Estranha",
    7: "",
}
# Category 6 has a type my-finance does not know, so it has no flow.
FLOWS = {
    1: "saida",
    2: "saida",
    3: "saida",
    4: "saida",
    5: "entrada",
    6: None,
    7: "saida",
}


def tx(
    description: str | None,
    value: str,
    day: date,
    category_id: int | None = 1,
    id: int = 1,
    installment_group: str | None = None,
) -> TransactionRow:
    if category_id is None:
        name, flow = "(sem categoria)", "saida"
    else:
        name, flow = NAMES[category_id], FLOWS[category_id]
    return TransactionRow(
        id=id,
        year=day.year,
        date=day,
        value=Decimal(value),
        description=description,
        category_id=category_id,
        category_name=name,
        category_type=flow,
        flow=flow,
        installment_group=installment_group,
        installment_number=1 if installment_group else None,
        installment_total=12 if installment_group else None,
    )


def monthly(
    description: str | None,
    value: str,
    months: range,
    day: int,
    category_id: int | None = 1,
    year: int = 2026,
    **extra,
) -> list[TransactionRow]:
    """The same expense once in each month of the given year."""
    return [
        tx(description, value, date(year, m, day), category_id, **extra)
        for m in months
    ]


def keys(report: RecurringReport) -> list[str]:
    return [item.key for item in report.items]


def only_item(report: RecurringReport) -> RecurringItem:
    [item] = report.items
    return item


ENEL_VALUES = ["180.10", "190.00", "200.00", "210.00", "233.70", "260.00"]

RENT_POWER_GYM_AND_NETFLIX = [
    *monthly("Aluguel", "2800.00", range(4, 11), 5, category_id=1),
    *(
        tx("Enel", value, date(2026, month, 15), category_id=2)
        for month, value in zip(range(4, 10), ENEL_VALUES)
    ),
    *monthly("Netflix", "55.90", range(5, 11), 3, category_id=4),
    *monthly("Academia", "120.00", range(7, 10), 2, category_id=3),
]


def test_rent_power_gym_and_netflix_give_the_published_example():
    report = detect_recurring(
        RENT_POWER_GYM_AND_NETFLIX, WINDOW, TODAY, 3, None
    )

    assert report == RecurringReport(
        items=(
            RecurringItem(
                key="Aluguel",
                category="Moradia",
                months_seen=6,
                avg=Decimal("2800.00"),
                min=Decimal("2800.00"),
                max=Decimal("2800.00"),
                last=Decimal("2800.00"),
                fixed=True,
                typical_day=5,
                paid_this_month=True,
                overdue_hint=False,
            ),
            RecurringItem(
                key="Enel",
                category="Contas",
                months_seen=6,
                avg=Decimal("212.30"),
                min=Decimal("180.10"),
                max=Decimal("260.00"),
                last=Decimal("260.00"),
                fixed=False,
                typical_day=15,
                paid_this_month=False,
                overdue_hint=False,
            ),
            RecurringItem(
                key="Academia",
                category="Saúde",
                months_seen=3,
                avg=Decimal("120.00"),
                min=Decimal("120.00"),
                max=Decimal("120.00"),
                last=Decimal("120.00"),
                fixed=True,
                typical_day=2,
                paid_this_month=False,
                overdue_hint=True,
            ),
            RecurringItem(
                key="Netflix",
                category="Assinaturas",
                months_seen=5,
                avg=Decimal("55.90"),
                min=Decimal("55.90"),
                max=Decimal("55.90"),
                last=Decimal("55.90"),
                fixed=True,
                typical_day=3,
                paid_this_month=True,
                overdue_hint=False,
            ),
        ),
        estimate=Decimal("3188.20"),
        has_data=True,
    )


def test_installments_income_blank_and_unknown_type_rows_never_recur():
    rows = [
        *monthly("Aluguel", "2800.00", range(4, 10), 5),
        *monthly("Notebook", "500.00", range(4, 10), 10, installment_group="g"),
        *monthly("Empresa X", "5000.00", range(4, 10), 5, category_id=5),
        *monthly("   ", "40.00", range(4, 10), 12),
        *monthly(None, "40.00", range(4, 10), 13),
        *monthly("Estranha", "99.00", range(4, 10), 20, category_id=6),
    ]

    report = detect_recurring(rows, WINDOW, TODAY, 3, None)

    assert keys(report) == ["Aluguel"]


def test_case_keeps_descriptions_apart_but_outer_spaces_do_not():
    rows = [
        # Netflix in April, June and August; NETFLIX in the other months.
        *monthly("Netflix", "55.90", range(4, 10, 2), 3),
        *monthly("NETFLIX", "55.90", range(5, 10, 2), 3),
        tx(" Netflix ", "10.00", date(2026, 9, 20)),
    ]

    report = detect_recurring(rows, WINDOW, TODAY, 3, None)

    assert {i.key: i.months_seen for i in report.items} == {
        "Netflix": 4,
        "NETFLIX": 3,
    }


def test_two_occurrences_in_the_same_month_add_up_to_one_month():
    rows = [
        tx("Feira", "50.00", date(2026, 5, 3)),
        tx("Feira", "50.00", date(2026, 5, 17)),
        tx("Feira", "100.00", date(2026, 6, 3)),
        tx("Feira", "100.00", date(2026, 7, 3)),
    ]

    item = only_item(detect_recurring(rows, WINDOW, TODAY, 3, None))

    assert item.months_seen == 3
    assert (item.avg, item.min, item.max) == (
        Decimal("100.00"),
        Decimal("100.00"),
        Decimal("100.00"),
    )
    assert item.fixed is True


def test_a_description_needs_min_months_distinct_months():
    rows = [
        *monthly("Três meses", "10.00", range(4, 7), 5),
        *monthly("Quatro meses", "10.00", range(4, 8), 5),
    ]

    report = detect_recurring(rows, WINDOW, TODAY, 4, None)

    assert keys(report) == ["Quatro meses"]
    assert report.items[0].months_seen == 4


def test_repeated_occurrences_in_a_month_do_not_count_as_more_months():
    # Three occurrences, but only in May and June.
    rows = [
        tx("Uber", "20.00", date(2026, 5, 3)),
        tx("Uber", "25.00", date(2026, 5, 20)),
        tx("Uber", "30.00", date(2026, 6, 8)),
    ]

    assert detect_recurring(rows, WINDOW, TODAY, 3, None).items == ()
    item = only_item(detect_recurring(rows, WINDOW, TODAY, 2, None))
    assert item.months_seen == 2
    assert (item.min, item.max) == (Decimal("30.00"), Decimal("45.00"))


@pytest.mark.parametrize(
    ("values", "fixed"),
    [
        # Mean 100 and population deviation exactly 5: the limit itself.
        (["95.00", "95.00", "105.00", "105.00"], True),
        # Deviation 5.01, just over 5% of the mean.
        (["94.99", "94.99", "105.01", "105.01"], False),
        # Legacy values that could not be read come in as zero.
        (["0.00", "0.00", "0.00"], True),
    ],
    ids=["exactly-five-percent", "just-above", "zero-mean"],
)
def test_amount_is_fixed_up_to_five_percent_of_variation(values, fixed):
    rows = [
        tx("Conta", value, date(2026, month, 5))
        for month, value in zip(range(4, 10), values)
    ]

    item = only_item(detect_recurring(rows, WINDOW, TODAY, 3, None))

    assert item.fixed is fixed


def test_typical_day_is_the_lower_median_of_every_occurrence_day():
    rows = [
        tx("Conta", "10.00", date(2026, 4, 3)),
        tx("Conta", "10.00", date(2026, 5, 4)),
        tx("Conta", "10.00", date(2026, 6, 28)),
        tx("Conta", "10.00", date(2026, 7, 30)),
    ]

    item = only_item(detect_recurring(rows, WINDOW, TODAY, 3, None))

    assert item.typical_day == 4


def test_category_comes_from_the_latest_occurrence_in_the_window():
    rows = [
        # An older row with a larger id does not win.
        tx("Conta", "10.00", date(2026, 7, 1), category_id=4, id=20),
        tx("Conta", "10.00", date(2026, 8, 1), category_id=1, id=2),
        # Same latest date: the larger id wins.
        tx("Conta", "5.00", date(2026, 9, 20), category_id=2, id=5),
        tx("Conta", "5.00", date(2026, 9, 20), category_id=3, id=9),
        # This month is outside the window and does not name the category.
        tx("Conta", "10.00", date(2026, 10, 1), category_id=7, id=30),
    ]

    item = only_item(detect_recurring(rows, WINDOW, TODAY, 3, None))

    assert item.category == "Saúde"


def test_unnamed_category_gets_its_label():
    rows = monthly("Conta", "10.00", range(4, 7), 5, category_id=7)

    item = only_item(detect_recurring(rows, WINDOW, TODAY, 3, None))

    assert item.category == "(sem nome)"


@pytest.mark.parametrize(
    ("day", "paid"),
    [(8, True), (9, False)],
    ids=["today", "after-today"],
)
def test_only_an_occurrence_this_month_up_to_today_is_paid(day, paid):
    rows = [
        *monthly("Conta", "10.00", range(4, 10), 9),
        tx("Conta", "10.00", date(2026, 10, day)),
    ]

    item = only_item(detect_recurring(rows, WINDOW, TODAY, 3, None))

    assert item.paid_this_month is paid


@pytest.mark.parametrize(
    ("typical_day", "overdue"),
    [(2, True), (3, False)],
    ids=["day-8-past-day-2-plus-5", "day-8-not-past-day-3-plus-5"],
)
def test_unpaid_is_hinted_overdue_only_past_five_days(typical_day, overdue):
    rows = monthly("Conta", "10.00", range(4, 10), typical_day)

    item = only_item(detect_recurring(rows, WINDOW, TODAY, 3, None))

    assert item.paid_this_month is False
    assert item.typical_day == typical_day
    assert item.overdue_hint is overdue


def test_paid_this_month_is_never_overdue():
    rows = [
        *monthly("Conta", "10.00", range(4, 10), 2),
        tx("Conta", "10.00", date(2026, 10, 1)),
    ]

    item = only_item(detect_recurring(rows, WINDOW, TODAY, 3, None))

    assert item.paid_this_month is True
    assert item.overdue_hint is False


def test_day_30_is_not_past_typical_day_28_plus_5():
    rows = monthly("Conta", "10.00", range(3, 9), 28)
    window = [(2026, m) for m in range(3, 9)]

    item = only_item(detect_recurring(rows, window, date(2026, 9, 30), 3, None))

    assert (item.typical_day, item.overdue_hint) == (28, False)


def test_months_outside_the_window_are_not_seen():
    rows = [
        # March is before the window and October is the current month.
        tx("Conta", "999.00", date(2026, 3, 1)),
        tx("Conta", "10.00", date(2026, 4, 10)),
        tx("Conta", "20.00", date(2026, 5, 12)),
        tx("Conta", "5.00", date(2026, 10, 1)),
    ]

    assert detect_recurring(rows, WINDOW, TODAY, 3, None).items == ()

    item = only_item(detect_recurring(rows, WINDOW, TODAY, 2, None))
    assert item.months_seen == 2
    assert (item.avg, item.min, item.max, item.last) == (
        Decimal("15.00"),
        Decimal("10.00"),
        Decimal("20.00"),
        Decimal("20.00"),
    )
    assert item.typical_day == 10


def test_equal_averages_follow_the_normalized_then_the_original_description():
    rows = [
        *monthly("Água", "10.00", range(4, 7), 5),
        *monthly("banca", "10.00", range(4, 7), 5),
        *monthly("agua", "10.00", range(4, 7), 5),
        *monthly("Loja", "50.00", range(4, 7), 5),
        # Seen once, so it is not recurring and stays out of the estimate.
        tx("Viagem", "1000.00", date(2026, 6, 5)),
    ]

    report = detect_recurring(rows, WINDOW, TODAY, 3, None)

    assert keys(report) == ["Loja", "agua", "Água", "banca"]
    assert report.estimate == Decimal("80.00")


def test_selection_keeps_only_its_categories_also_for_this_month_payment():
    rows = [
        *monthly("Aluguel", "2800.00", range(4, 10), 5, category_id=1),
        # Paid this month, but under a category that was not asked for.
        tx("Aluguel", "2800.00", date(2026, 10, 5), category_id=2),
        *monthly("Enel", "200.00", range(4, 10), 15, category_id=2),
        *monthly("Farmácia", "30.00", range(4, 10), 15, category_id=None),
    ]
    selection = CategorySelection(frozenset({1}), include_uncategorized=True)

    report = detect_recurring(rows, WINDOW, TODAY, 3, selection)

    assert keys(report) == ["Aluguel", "Farmácia"]
    assert report.items[0].paid_this_month is False
    assert report.estimate == Decimal("2830.00")


def test_no_expense_row_in_the_window_has_no_data():
    rows = [
        *monthly("Empresa X", "5000.00", range(4, 10), 5, category_id=5),
        tx("Aluguel", "2800.00", date(2026, 10, 5)),
        tx("Aluguel", "2800.00", date(2026, 3, 5)),
    ]

    report = detect_recurring(rows, WINDOW, TODAY, 3, None)

    assert report == RecurringReport(
        items=(), estimate=Decimal(0), has_data=False
    )


def test_expenses_that_do_not_recur_still_have_data():
    rows = [
        tx("Viagem", "1000.00", date(2026, 6, 5)),
        tx("Presente", "80.00", date(2026, 7, 5)),
    ]

    report = detect_recurring(rows, WINDOW, TODAY, 3, None)

    assert report == RecurringReport(
        items=(), estimate=Decimal(0), has_data=True
    )
