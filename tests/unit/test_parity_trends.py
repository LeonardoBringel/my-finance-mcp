"""Monthly trend and spending by category match the my-finance dashboard."""

import pytest

from tests.unit.parity_support import (
    call_tool,
    cents,
    load_golden,
    parity_server,
)
from tests.unit.test_parity_summary import month_period

GOLDEN = load_golden()
# Trend field and the field of the dashboard annual chart it mirrors.
ANNUAL_FIELDS = {
    "entradas": "entrada",
    "saidas": "saida",
    "investimentos": "investimento",
    "saldo": "saldo",
    "saldo_acumulado_ano": "saldo_acumulado",
}
# Flow of the tool and the dashboard list of category totals for it.
CATEGORY_LISTS = {"saida": "expenses_by_cat", "entrada": "income_by_cat"}


@pytest.mark.parametrize("year", sorted(GOLDEN["annual"]))
def test_year_trend_matches_the_dashboard_annual_chart_to_the_cent(year):
    expected = [
        {"month": f"{year}-{point['month']}"}
        | {field: cents(point[key]) for field, key in ANNUAL_FIELDS.items()}
        for point in GOLDEN["annual"][year]
    ]

    data = call_tool(
        parity_server(),
        "get_monthly_trend",
        {"months": 12, "end_month": f"{year}-12"},
    )["data"]

    assert data["mode"] == "totals"
    assert [
        {"month": point["month"]}
        | {field: cents(point[field]) for field in ANNUAL_FIELDS}
        for point in data["series"]
    ] == expected


@pytest.mark.parametrize("flow", sorted(CATEGORY_LISTS))
@pytest.mark.parametrize("month", sorted(GOLDEN["months"]))
def test_month_category_totals_match_the_dashboard_to_the_cent(month, flow):
    expected = GOLDEN["months"][month][CATEGORY_LISTS[flow]]

    data = call_tool(
        parity_server(),
        "get_spending_by_category",
        month_period(month) | {"flow": flow, "top_n": 30},
    )["data"]

    assert data["others"] is None
    assert sorted(
        (c["category"], cents(c["total"])) for c in data["categories"]
    ) == sorted((c["category"], cents(c["total"])) for c in expected)
