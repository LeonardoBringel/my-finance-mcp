"""Monthly series of dashboard totals over decrypted rows."""

from datetime import date
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.services.trend import monthly_totals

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
