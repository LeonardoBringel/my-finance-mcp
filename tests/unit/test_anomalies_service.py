"""Expense categories that spent well above their own recent pattern."""

from datetime import date
from decimal import Decimal

import pytest

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.categories import CategorySelection
from my_finance_mcp.services.anomalies import (
    Anomaly,
    AnomalyReport,
    detect_anomalies,
)

TODAY = date(2026, 10, 8)
AUGUST = (2026, 8)
SEPTEMBER = (2026, 9)
OCTOBER = (2026, 10)
LONG_AGO = date(2024, 1, 15)

CATEGORIES = {
    1: ("Lazer", "saida"),
    2: ("Viagem", "saida"),
    3: ("Mercado", "saida"),
    4: ("Pet", "saida"),
    5: ("Restaurante", "saida"),
    6: ("Salário", "entrada"),
    7: ("Estranha", None),
    10: ("Água", "saida"),
    11: ("agua", "saida"),
    12: ("Banana", "saida"),
    13: ("Zeta", "saida"),
    14: ("agua", "saida"),
}


def tx(
    category_id: int | None,
    month: tuple[int, int],
    value: str,
    day: int = 10,
    id: int = 1,
    description: str | None = None,
    installment_group: str | None = None,
) -> TransactionRow:
    """A row of the category in that month; None is the uncategorized."""
    if category_id is None:
        name, flow = "(sem categoria)", "saida"
    else:
        name, flow = CATEGORIES[category_id]
    year, number = month
    return TransactionRow(
        id=id,
        year=year,
        date=date(year, number, day),
        value=Decimal(value),
        description=description,
        category_id=category_id,
        category_name=name,
        category_type=flow,
        flow=flow,
        installment_group=installment_group,
        installment_number=None,
        installment_total=None,
    )


def before(
    category_id: int | None,
    values: list[str | None],
    target: tuple[int, int] = SEPTEMBER,
) -> list[TransactionRow]:
    """One row a month for the months right before target, oldest first.

    None leaves that month without any row.
    """
    year, month = target
    rows = []
    for back, value in enumerate(reversed(values), start=1):
        index = year * 12 + month - 1 - back
        if value is not None:
            rows.append(tx(category_id, (index // 12, index % 12 + 1), value))
    return rows


def run(
    rows,
    targets=(SEPTEMBER,),
    sensitivity="media",
    first_date=LONG_AGO,
    selection=None,
) -> AnomalyReport:
    """The anomalies of the rows with today fixed and long user history."""
    return detect_anomalies(
        rows, list(targets), TODAY, first_date, selection, sensitivity
    )


def flagged(report: AnomalyReport) -> list[tuple[tuple[int, int], str, str]]:
    """Month, category and kind of each anomaly, in report order."""
    return [(a.month, a.category, a.kind) for a in report.anomalies]


SHOW = tx(1, SEPTEMBER, "540.00", 13, id=11, description="Show")
BAR = tx(1, SEPTEMBER, "180.00", 20, id=12, description="Bar")
CINEMA = tx(1, SEPTEMBER, "140.00", 5, id=13, description="Cinema")
PIPOCA = tx(1, SEPTEMBER, "120.00", 27, id=14, description="Pipoca")
PASSAGEM = tx(2, SEPTEMBER, "450.00", 22, id=21, description="Passagem")

SEPTEMBER_EXAMPLE = [
    *before(1, ["300.00", "310.00", "320.00", "290.00", "310.00", "330.00"]),
    PIPOCA,
    CINEMA,
    SHOW,
    BAR,
    tx(2, (2025, 12), "200.00", 3, id=20, description="Hotel"),
    PASSAGEM,
    *before(3, ["1000.00"] * 6),
    tx(3, SEPTEMBER, "1100.00"),
    tx(4, AUGUST, "50.00"),
    tx(4, SEPTEMBER, "80.00"),
]


def test_september_example_flags_leisure_and_travel_and_skips_the_pet():
    report = run(SEPTEMBER_EXAMPLE, first_date=date(2025, 12, 3))

    assert report == AnomalyReport(
        anomalies=(
            Anomaly(
                month=SEPTEMBER,
                category_key=1,
                category="Lazer",
                kind="acima_do_padrao",
                total=Decimal("980.00"),
                median=Decimal("310.00"),
                excess=Decimal("670.00"),
                # Median 310 and MAD 10: the 10% of the median floor, 31,
                # is the scale. The score is compared and kept unrounded.
                score=Decimal(670) / Decimal(31),
                partial=False,
                top=(SHOW, BAR, CINEMA),
            ),
            Anomaly(
                month=SEPTEMBER,
                category_key=2,
                category="Viagem",
                kind="gasto_novo",
                total=Decimal("450.00"),
                median=Decimal(0),
                excess=Decimal("450.00"),
                score=None,
                partial=False,
                top=(PASSAGEM,),
            ),
        ),
        skipped=("Pet",),
        user_history_short=False,
        has_data=True,
    )


RESTAURANT = [
    *before(5, ["200.00", "180.00", "220.00", "160.00", "240.00", "200.00"]),
    tx(5, SEPTEMBER, "265.00"),
]


@pytest.mark.parametrize(
    ("sensitivity", "expected"),
    [("baixa", False), ("media", False), ("alta", True)],
)
def test_restaurant_with_score_2_2_is_flagged_only_on_high(
    sensitivity, expected
):
    report = run(RESTAURANT, sensitivity=sensitivity)

    assert bool(report.anomalies) is expected
    if expected:
        [anomaly] = report.anomalies
        assert anomaly.kind == "acima_do_padrao"
        # Median 200 and MAD 20: 1.4826 x 20 beats both other floors.
        assert anomaly.median == Decimal(200)
        assert anomaly.excess == Decimal(65)
        assert anomaly.score == Decimal(65) / Decimal("29.652")


# Months alternate 100 and 300: median 200, MAD 100, scale 148.26.
ALTERNATING = ["100.00", "300.00"] * 3


@pytest.mark.parametrize(
    ("sensitivity", "at_threshold", "below", "threshold"),
    [
        ("baixa", "718.91", "718.90", "3.5"),
        ("media", "570.65", "570.64", "2.5"),
        ("alta", "422.39", "422.38", "1.5"),
    ],
)
def test_score_exactly_at_the_threshold_is_flagged_and_just_below_is_not(
    sensitivity, at_threshold, below, threshold
):
    base = before(5, ALTERNATING)

    on_it = run(
        [*base, tx(5, SEPTEMBER, at_threshold)], sensitivity=sensitivity
    )
    under = run([*base, tx(5, SEPTEMBER, below)], sensitivity=sensitivity)

    [anomaly] = on_it.anomalies
    assert anomaly.score == Decimal(threshold)
    assert under.anomalies == ()
    assert under.skipped == ()


def test_excess_below_50_is_not_flagged_even_with_a_high_score():
    # Median 100 and MAD 0: the R$ 20 floor is the scale. 49.99 over the
    # median scores 2.4995, above the high threshold, and is 50% of it.
    base = before(5, ["100.00"] * 6)

    under = run([*base, tx(5, SEPTEMBER, "149.99")], sensitivity="alta")
    at = run([*base, tx(5, SEPTEMBER, "150.00")], sensitivity="alta")

    assert under.anomalies == ()
    assert [a.excess for a in at.anomalies] == [Decimal("50.00")]


def test_excess_below_30_percent_of_the_median_is_not_flagged():
    # Median 1000 and MAD 0: the 10% floor, 100, is the scale. 299.99 over
    # the median scores 2.9999, above the medium threshold.
    base = before(5, ["1000.00"] * 6)

    under = run([*base, tx(5, SEPTEMBER, "1299.99")])
    at = run([*base, tx(5, SEPTEMBER, "1300.00")])

    assert under.anomalies == ()
    assert [(a.excess, a.score) for a in at.anomalies] == [
        (Decimal("300.00"), Decimal(3))
    ]


def test_large_excess_with_a_score_below_the_threshold_is_not_flagged():
    # Excess 300 is far above R$ 50 and 30% of the median 200, but the
    # scale 148.26 brings the score to 2.02.
    rows = [*before(5, ALTERNATING), tx(5, SEPTEMBER, "500.00")]

    assert run(rows, sensitivity="media").anomalies == ()
    assert [a.excess for a in run(rows, sensitivity="alta").anomalies] == [
        Decimal("300.00")
    ]


def test_months_without_spending_count_as_zero_in_the_baseline():
    # Only June, July and August had rows: with the three empty months the
    # median is 50, not 200, and the MAD is 50.
    rows = [*before(5, [None, None, None, "100.00", "200.00", "300.00"])]
    rows.append(tx(5, SEPTEMBER, "400.00"))

    [anomaly] = run(rows).anomalies

    assert anomaly.median == Decimal(50)
    assert anomaly.excess == Decimal(350)
    assert anomaly.score == Decimal(350) / Decimal("74.13")


def test_twenty_reais_floor_wins_when_the_baseline_is_flat_and_small():
    rows = [*before(5, ["100.00"] * 6), tx(5, SEPTEMBER, "200.00")]

    [anomaly] = run(rows).anomalies

    assert anomaly.score == Decimal(5)


@pytest.mark.parametrize("sensitivity", ["baixa", "media", "alta"])
def test_zero_median_and_100_spent_is_new_spending_on_every_level(sensitivity):
    report = run([tx(5, SEPTEMBER, "100.00")], sensitivity=sensitivity)

    [anomaly] = report.anomalies
    assert anomaly.kind == "gasto_novo"
    assert (anomaly.total, anomaly.median, anomaly.excess) == (
        Decimal("100.00"),
        Decimal(0),
        Decimal("100.00"),
    )
    assert anomaly.score is None


def test_zero_median_below_100_with_enough_category_history_is_ignored():
    # The only baseline row is in June: three months of category history,
    # and five empty months keep the median at zero.
    rows = [*before(5, [None, None, None, "10.00", None, None])]
    rows.append(tx(5, SEPTEMBER, "99.99"))

    report = run(rows)

    assert report.anomalies == ()
    assert report.skipped == ()


def test_short_user_history_skips_the_month_for_every_category_with_spending():
    rows = [
        *RESTAURANT,
        tx(5, SEPTEMBER, "5000.00"),
        tx(2, SEPTEMBER, "450.00"),
        # Spent before the month, nothing in it: nothing to skip.
        tx(3, AUGUST, "1000.00"),
    ]

    # July and August before September: two months of history.
    short = run(rows, first_date=date(2026, 7, 1))
    enough = run(rows, first_date=date(2026, 6, 30))

    assert short == AnomalyReport(
        anomalies=(),
        skipped=("Restaurante", "Viagem"),
        user_history_short=True,
        has_data=True,
    )
    assert enough.user_history_short is False
    assert flagged(enough) == [
        (SEPTEMBER, "Restaurante", "acima_do_padrao"),
        (SEPTEMBER, "Viagem", "gasto_novo"),
    ]


def test_no_first_transaction_skips_the_month():
    report = run([tx(5, SEPTEMBER, "150.00")], first_date=None)

    assert report.skipped == ("Restaurante",)
    assert report.user_history_short is True


def test_category_whose_month_sums_to_zero_is_not_skipped_on_short_history():
    # A legacy row with an unreadable value is read as zero.
    rows = [tx(5, SEPTEMBER, "0.00"), tx(2, SEPTEMBER, "450.00")]

    report = run(rows, first_date=date(2026, 7, 1))

    assert report.skipped == ("Viagem",)
    assert report.user_history_short is True


def test_purchase_and_refund_in_the_month_is_neither_skipped_nor_flagged():
    # The category starts in the target month, so a positive total would
    # send it to skipped for lack of category history.
    rows = [tx(4, SEPTEMBER, "40.00", id=1), tx(4, SEPTEMBER, "-40.00", id=2)]

    report = run(rows)

    assert report.skipped == ()
    assert report.anomalies == ()


def test_skipped_names_follow_the_normalized_name_then_the_name():
    rows = [
        tx(12, SEPTEMBER, "10.00", id=1),
        tx(10, SEPTEMBER, "10.00", id=2),
        tx(11, SEPTEMBER, "10.00", id=3),
    ]

    report = run(rows, first_date=date(2026, 7, 1))

    # By code point alone "Banana" would come first and "Água" last.
    assert report.skipped == ("agua", "Água", "Banana")


@pytest.mark.parametrize(
    ("total", "skipped", "kinds"),
    [
        ("80.00", ("Pet",), []),
        ("150.00", (), [(SEPTEMBER, "Pet", "gasto_novo")]),
    ],
    ids=["below-100", "above-100"],
)
def test_category_with_two_months_of_history_is_skipped_unless_new_spending(
    total, skipped, kinds
):
    rows = [tx(4, (2026, 7), "40.00"), tx(4, SEPTEMBER, total)]

    report = run(rows)

    assert report.skipped == skipped
    assert flagged(report) == kinds
    assert report.user_history_short is False


def test_installments_count_in_the_category_total():
    rows = [
        *before(5, ["100.00"] * 6),
        tx(5, SEPTEMBER, "100.00"),
        tx(5, SEPTEMBER, "100.00", id=2, installment_group="g-1"),
    ]

    [anomaly] = run(rows).anomalies

    assert anomaly.total == Decimal("200.00")
    assert anomaly.excess == Decimal("100.00")


def test_rows_without_category_are_analyzed_as_uncategorized():
    rows = [*before(None, ["100.00"] * 6), tx(None, SEPTEMBER, "200.00")]

    [anomaly] = run(rows).anomalies

    assert (anomaly.category_key, anomaly.category) == (None, "(sem categoria)")
    assert anomaly.kind == "acima_do_padrao"


def test_top_keeps_the_three_largest_rows_newest_then_highest_id_on_ties():
    largest = tx(5, SEPTEMBER, "300.00", 1, id=1)
    newest = tx(5, SEPTEMBER, "200.00", 20, id=2)
    higher_id = tx(5, SEPTEMBER, "200.00", 15, id=9)
    lower_id = tx(5, SEPTEMBER, "200.00", 15, id=8)
    small = tx(5, SEPTEMBER, "100.00", 28, id=10)
    rows = [*before(5, ["100.00"] * 6), small, lower_id, higher_id, newest]
    rows.append(largest)

    [anomaly] = run(rows).anomalies

    assert anomaly.top == (largest, newest, higher_id)


def test_each_target_month_uses_its_own_baseline_and_skips_list_once():
    rows = [
        # February to July give August a median of 250; March to August
        # give September a median of 130.
        *before(5, ["400.00"] * 3 + ["100.00"] * 3, AUGUST),
        tx(5, AUGUST, "160.00"),
        tx(5, SEPTEMBER, "400.00"),
        # First row in July: short category history in both months.
        tx(4, (2026, 7), "50.00"),
        tx(4, AUGUST, "60.00"),
        tx(4, SEPTEMBER, "70.00"),
    ]

    report = run(rows, targets=(AUGUST, SEPTEMBER))

    [anomaly] = report.anomalies
    assert (anomaly.month, anomaly.category) == (SEPTEMBER, "Restaurante")
    assert (anomaly.median, anomaly.excess) == (Decimal(130), Decimal(270))
    assert report.skipped == ("Pet",)


def test_current_month_counts_only_rows_up_to_today_and_is_partial():
    on_fifth = tx(5, OCTOBER, "150.00", 5, id=1)
    today = tx(5, OCTOBER, "50.00", 8, id=2)
    future = tx(5, OCTOBER, "1000.00", 20, id=3)
    rows = [*before(5, ["100.00"] * 6, OCTOBER), future, today, on_fifth]

    [anomaly] = run(rows, targets=(OCTOBER,)).anomalies

    assert anomaly.total == Decimal("200.00")
    assert anomaly.top == (on_fifth, today)
    assert anomaly.partial is True


def spike(category_id, month, total="200.00"):
    """A flat 100 baseline and a spike in month: excess 100 at total 200."""
    return [
        *before(category_id, ["100.00"] * 6, month),
        tx(category_id, month, total),
    ]


def test_equal_excess_follows_month_then_normalized_name_then_name_then_id():
    # Code point order alone would put Banana first and Água last; the input
    # order and the ids alone give other orders too.
    rows = [
        *spike(12, SEPTEMBER),
        *spike(10, SEPTEMBER),
        *spike(14, SEPTEMBER),
        *spike(11, SEPTEMBER),
        *spike(13, AUGUST),
        *spike(5, SEPTEMBER, "300.00"),
    ]

    report = run(rows, targets=(AUGUST, SEPTEMBER))

    assert [
        (a.month, a.category, a.category_key) for a in report.anomalies
    ] == [
        (SEPTEMBER, "Restaurante", 5),
        (AUGUST, "Zeta", 13),
        (SEPTEMBER, "agua", 11),
        (SEPTEMBER, "agua", 14),
        (SEPTEMBER, "Água", 10),
        (SEPTEMBER, "Banana", 12),
    ]


def test_selection_analyzes_only_its_categories_and_income_never_flags():
    rows = [
        *RESTAURANT,
        *before(3, ["1000.00"] * 6),
        tx(3, SEPTEMBER, "5000.00"),
        *before(6, ["5000.00"] * 6),
        tx(6, SEPTEMBER, "20000.00"),
        tx(4, SEPTEMBER, "80.00"),
        tx(None, SEPTEMBER, "500.00"),
    ]
    selection = CategorySelection(
        frozenset({5, 6}), include_uncategorized=False
    )

    report = run(rows, sensitivity="alta", selection=selection)

    assert flagged(report) == [(SEPTEMBER, "Restaurante", "acima_do_padrao")]
    assert report.skipped == ()


def test_no_expense_row_in_the_target_months_has_no_data():
    rows = [
        *before(5, ["100.00"] * 6),
        tx(6, SEPTEMBER, "5000.00"),
        tx(7, SEPTEMBER, "300.00"),
        # After today, so it does not count yet.
        tx(5, OCTOBER, "300.00", 20),
    ]

    report = run(rows, targets=(SEPTEMBER, OCTOBER))

    assert report == AnomalyReport(
        anomalies=(), skipped=(), user_history_short=False, has_data=False
    )


def test_expense_rows_without_anomaly_still_have_data():
    rows = [*before(3, ["1000.00"] * 6), tx(3, SEPTEMBER, "1000.00")]

    report = run(rows)

    assert report.anomalies == ()
    assert report.has_data is True
