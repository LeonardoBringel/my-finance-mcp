"""Monthly series of dashboard totals over decrypted rows."""

from datetime import date
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.services.trend import (
    SeriesTarget,
    category_series,
    monthly_totals,
    series_stats,
)

TODAY = date(2026, 10, 8)


def tx(day: date, value: str, flow: str | None) -> TransactionRow:
    return TransactionRow(
        id=1,
        year=day.year,
        date=day,
        value=Decimal(value),
        description=None,
        category_id=1,
        category_name="Mercado",
        category_type=flow,
        flow=flow,
        installment_group=None,
        installment_number=None,
        installment_total=None,
    )


def test_window_keeps_every_month_in_order_and_zeroes_months_without_rows():
    rows = [
        tx(date(2026, 7, 5), "1000.00", "entrada"),
        tx(date(2026, 7, 6), "400.00", "saida"),
        tx(date(2026, 9, 5), "800.00", "entrada"),
        tx(date(2026, 9, 9), "150.00", "investimento"),
    ]

    series = monthly_totals(rows, [(2026, 7), (2026, 8), (2026, 9)], TODAY)

    assert [point.month for point in series] == [
        (2026, 7),
        (2026, 8),
        (2026, 9),
    ]
    august = series[1]
    assert (
        august.entradas,
        august.saidas,
        august.investimentos,
        august.saldo,
    ) == (Decimal("0"),) * 4
    # An empty month carries the year-to-date balance forward unchanged.
    assert [point.saldo_acumulado_ano for point in series] == [
        Decimal("600.00"),
        Decimal("600.00"),
        Decimal("1400.00"),
    ]


def test_year_to_date_balance_restarts_in_january():
    rows = []
    for year, month in [(2025, m) for m in range(1, 13)] + [
        (2026, 1),
        (2026, 2),
    ]:
        rows.append(tx(date(year, month, 3), "300.00", "entrada"))
        rows.append(tx(date(year, month, 20), "200.00", "saida"))

    series = monthly_totals(rows, [(2025, 12), (2026, 1), (2026, 2)], TODAY)

    assert [point.saldo for point in series] == [Decimal("100.00")] * 3
    assert [point.saldo_acumulado_ano for point in series] == [
        Decimal("1200.00"),
        Decimal("100.00"),
        Decimal("200.00"),
    ]


def test_year_to_date_balance_includes_months_before_the_window():
    rows = [
        tx(date(2026, month, 10), "1000.00", "entrada") for month in range(1, 7)
    ]
    rows += [
        tx(date(2026, month, 11), "400.00", "saida") for month in range(1, 7)
    ]
    rows += [
        tx(date(2026, 7, 10), "500.00", "entrada"),
        tx(date(2026, 7, 11), "200.00", "saida"),
    ]

    series = monthly_totals(rows, [(2026, 7), (2026, 8), (2026, 9)], TODAY)

    # January to June add 6 x 600.00 before July's own 300.00.
    assert series[0].saldo == Decimal("300.00")
    assert series[0].saldo_acumulado_ano == Decimal("3900.00")
    assert series[2].saldo_acumulado_ano == Decimal("3900.00")


def test_investments_stay_out_of_the_balance_and_of_the_year_to_date_balance():
    rows = [
        tx(date(2026, 8, 1), "5000.00", "entrada"),
        tx(date(2026, 8, 2), "1000.00", "saida"),
        tx(date(2026, 8, 3), "2500.00", "investimento"),
        tx(date(2026, 9, 1), "900.00", "investimento"),
        # A row of an unknown category type counts in no total.
        tx(date(2026, 9, 2), "777.00", None),
    ]

    august, september = monthly_totals(rows, [(2026, 8), (2026, 9)], TODAY)

    assert august.entradas == Decimal("5000.00")
    assert august.saidas == Decimal("1000.00")
    assert august.investimentos == Decimal("2500.00")
    assert august.saldo == Decimal("4000.00")
    assert august.saldo_acumulado_ano == Decimal("4000.00")
    assert september.investimentos == Decimal("900.00")
    assert (september.entradas, september.saidas, september.saldo) == (
        Decimal("0"),
    ) * 3
    assert september.saldo_acumulado_ano == Decimal("4000.00")


def test_only_the_month_of_today_is_partial_and_later_months_are_future():
    window = [(2026, 8), (2026, 9), (2026, 10), (2026, 11), (2026, 12)]

    series = monthly_totals([], window, TODAY)

    assert [(point.month, point.partial, point.future) for point in series] == [
        ((2026, 8), False, False),
        ((2026, 9), False, False),
        ((2026, 10), True, False),
        ((2026, 11), False, True),
        ((2026, 12), False, True),
    ]


def category_tx(
    day: date, value: str, category_id: int | None, flow: str | None
) -> TransactionRow:
    return TransactionRow(
        id=1,
        year=day.year,
        date=day,
        value=Decimal(value),
        description=None,
        category_id=category_id,
        category_name="(sem categoria)" if category_id is None else "Nome",
        category_type=flow if category_id is not None else None,
        flow=flow,
        installment_group=None,
        installment_number=None,
        installment_total=None,
    )


WINDOW = [(2026, 7), (2026, 8), (2026, 9)]
MERCADO = SeriesTarget(key=3, name="Mercado", flow="saida")
SALARIO = SeriesTarget(key=1, name="Salário", flow="entrada")
UNCATEGORIZED = SeriesTarget(key=None, name="(sem categoria)", flow="saida")
UNKNOWN_TYPE = SeriesTarget(key=9, name="Estranha", flow=None)


def test_category_series_follow_the_target_order_with_every_window_month():
    rows = [
        category_tx(date(2026, 7, 2), "100.00", 3, "saida"),
        category_tx(date(2026, 7, 20), "50.50", 3, "saida"),
        category_tx(date(2026, 9, 1), "80.00", 3, "saida"),
        category_tx(date(2026, 8, 5), "5000.00", 1, "entrada"),
        # Another category and a month outside the window stay out.
        category_tx(date(2026, 7, 3), "999.00", 4, "saida"),
        category_tx(date(2026, 6, 30), "999.00", 3, "saida"),
    ]

    series = category_series(rows, WINDOW, [SALARIO, MERCADO])

    assert [(s.key, s.name, s.flow) for s in series] == [
        (1, "Salário", "entrada"),
        (3, "Mercado", "saida"),
    ]
    assert series[0].points == [
        ((2026, 7), Decimal("0")),
        ((2026, 8), Decimal("5000.00")),
        ((2026, 9), Decimal("0")),
    ]
    assert series[1].points == [
        ((2026, 7), Decimal("150.50")),
        ((2026, 8), Decimal("0")),
        ((2026, 9), Decimal("80.00")),
    ]


def test_uncategorized_target_sums_the_rows_without_category_as_expenses():
    rows = [
        category_tx(date(2026, 8, 2), "30.00", None, "saida"),
        category_tx(date(2026, 8, 9), "12.25", None, "saida"),
        category_tx(date(2026, 8, 9), "70.00", 3, "saida"),
    ]

    [series] = category_series(rows, WINDOW, [UNCATEGORIZED])

    assert (series.key, series.name, series.flow) == (
        None,
        "(sem categoria)",
        "saida",
    )
    assert [value for _, value in series.points] == [
        Decimal("0"),
        Decimal("42.25"),
        Decimal("0"),
    ]


def test_category_of_unknown_type_gives_a_zero_series_without_flow():
    rows = [category_tx(date(2026, 8, 2), "777.00", 9, None)]

    [series] = category_series(rows, WINDOW, [UNKNOWN_TYPE])

    assert series.flow is None
    assert series.points == [(month, Decimal("0")) for month in WINDOW]


def closed(*values: str) -> list[tuple[tuple[int, int], Decimal, bool]]:
    return [
        ((2026, index + 1), Decimal(value), True)
        for index, value in enumerate(values)
    ]


def test_stats_of_an_even_count_take_the_mean_of_the_two_middle_values():
    stats = series_stats(closed("10", "30", "20", "40"))

    assert stats.avg == Decimal("25")
    assert stats.median == Decimal("25")
    assert stats.min == ((2026, 1), Decimal("10"))
    assert stats.max == ((2026, 4), Decimal("40"))


def test_stats_of_an_odd_count_take_the_middle_value_as_median():
    stats = series_stats(closed("10", "30", "20"))

    assert stats.median == Decimal("20")
    assert stats.avg == Decimal("20")


def test_stats_ignore_the_partial_month_and_future_months():
    points = closed("10", "30") + [
        ((2026, 3), Decimal("5000"), False),
        ((2026, 4), Decimal("0"), False),
    ]

    stats = series_stats(points)

    assert stats.avg == Decimal("20")
    assert stats.median == Decimal("20")
    assert stats.min == ((2026, 1), Decimal("10"))
    assert stats.max == ((2026, 2), Decimal("30"))


def test_ties_of_min_and_max_go_to_the_oldest_month():
    # Given newest first, so the oldest month must win by its date.
    points = list(reversed(closed("10", "40", "10", "40")))

    stats = series_stats(points)

    assert stats.min == ((2026, 1), Decimal("10"))
    assert stats.max == ((2026, 2), Decimal("40"))


def test_stats_are_none_without_a_closed_month():
    points = [
        ((2026, 10), Decimal("120"), False),
        ((2026, 11), Decimal("0"), False),
    ]

    assert series_stats(points) is None
    assert series_stats([]) is None
