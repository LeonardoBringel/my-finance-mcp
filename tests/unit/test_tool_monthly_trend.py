"""get_monthly_trend through an in-memory MCP client."""

from datetime import date
from decimal import Decimal

import anyio
import jsonschema
import pytest
from mcp import Client

from my_finance_mcp.auth.identity import AuthenticatedUser
from my_finance_mcp.data.rows import CategoryRow, LoadedRows, TransactionRow
from my_finance_mcp.domain.category_types import flow_of
from my_finance_mcp.server.app import build_mcp_server
from my_finance_mcp.server.runtime import ToolRuntime
from my_finance_mcp.server.tools.trends import TrendTools

TOOL_NAME = "get_monthly_trend"
TODAY = date(2026, 10, 8)

PUBLISHED_DESCRIPTION = (
    "Série mensal de entradas, saídas, investimentos e saldo, ou de "
    'categorias específicas. Use para tendências ("meus gastos estão '
    'subindo?", "como evoluiu Mercado no ano?"). Sem categories, devolve os '
    "totais de cada mês. Com categories, devolve a série de cada categoria. "
    "O mês corrente vem marcado como parcial e fica fora das estatísticas."
)


def category(id: int, name: str, type: str | None) -> CategoryRow:
    return CategoryRow(id=id, name=name, type=type, flow=flow_of(type))


CATEGORIES = [
    category(1, "Mercado", "saida"),
    category(2, "Salário", "entrada"),
    category(3, "Lazer", "saida"),
    category(4, "Lázer", "ambos"),
    category(5, "Tesouro", "investimento"),
    category(6, "Estranha", "xpto"),
]
BY_ID = {c.id: c for c in CATEGORIES}


def tx(day: date, value: str, category_id: int | None = 1) -> TransactionRow:
    if category_id is None:
        name, type, flow = "(sem categoria)", None, "saida"
    else:
        found = BY_ID[category_id]
        name, type, flow = found.name, found.type, found.flow
    return TransactionRow(
        id=1,
        year=day.year,
        date=day,
        value=Decimal(value),
        description=None,
        category_id=category_id,
        category_name=name,
        category_type=type,
        flow=flow,
        installment_group=None,
        installment_number=None,
        installment_total=None,
    )


class FakeUserData:
    """Serves fixed rows and categories and records every period asked."""

    def __init__(self, rows=(), skipped=0, categories=CATEGORIES) -> None:
        self.loaded = LoadedRows(rows=tuple(rows), skipped=skipped)
        self._categories = list(categories)
        self.calls: list[tuple[date, date]] = []

    def transactions_between(self, start: date, end: date) -> LoadedRows:
        self.calls.append((start, end))
        return self.loaded

    def categories(self):
        return self._categories

    def category_counts(self):
        raise AssertionError("the trend must not read category counts")

    def available_years(self):
        raise AssertionError("the trend must not read available years")

    def installments(self):
        raise AssertionError("the trend must not read installments")


class FixedClock:
    def today(self) -> date:
        return TODAY


class Harness:
    def __init__(self, data: FakeUserData) -> None:
        self.data = data
        self.user_data_requests = 0
        runtime = ToolRuntime(
            FixedClock(),
            schema_check=lambda: None,
            user_data=self._user_data,
            identity=lambda: AuthenticatedUser(user_id=42, jti="j-1"),
        )
        self.server = build_mcp_server(runtime, tool_modules=(TrendTools(),))

    def _user_data(self, user_id, cache):
        # The runtime asks for the user data right before it runs the
        # handler, so this count tells whether the handler ran.
        self.user_data_requests += 1
        return self.data

    def call(self, arguments):
        async def main():
            async with Client(self.server) as client:
                [tool] = (await client.list_tools()).tools
                result = await client.call_tool(TOOL_NAME, arguments)
                return tool, result

        return anyio.run(main)

    def call_ok(self, arguments):
        tool, result = self.call(arguments)
        assert result.is_error is False
        jsonschema.validate(result.structured_content, tool.output_schema)
        return result.structured_content

    def list_tool(self):
        async def main():
            async with Client(self.server) as client:
                [tool] = (await client.list_tools()).tools
                return tool

        return anyio.run(main)


def error_text(result) -> str:
    assert result.is_error is True
    [block] = result.content
    return block.text


def months_of(series) -> list[str]:
    return [point["month"] for point in series]


TWELVE_MONTH_ROWS = [
    # Before the window, it only feeds the 2025 year-to-date balance.
    tx(date(2025, 3, 10), "1000.00", 2),
    tx(date(2025, 11, 5), "300.00"),
    tx(date(2025, 12, 5), "500.00"),
    tx(date(2026, 1, 5), "2000.00", 2),
    tx(date(2026, 1, 6), "100.00"),
    tx(date(2026, 10, 2), "9000.00"),
    tx(date(2026, 10, 3), "50.00", 5),
]


def test_default_series_ends_in_the_month_of_today_with_it_partial():
    harness = Harness(FakeUserData(TWELVE_MONTH_ROWS))

    content = harness.call_ok({})

    data = content["data"]
    assert data["mode"] == "totals"
    assert months_of(data["series"]) == [
        "2025-11",
        "2025-12",
        "2026-01",
        "2026-02",
        "2026-03",
        "2026-04",
        "2026-05",
        "2026-06",
        "2026-07",
        "2026-08",
        "2026-09",
        "2026-10",
    ]
    assert [p["month"] for p in data["series"] if p["partial"]] == ["2026-10"]
    first, second, third = data["series"][:3]
    assert first == {
        "month": "2025-11",
        "entradas": 0.0,
        "saidas": 300.0,
        "investimentos": 0.0,
        "saldo": -300.0,
        "saldo_acumulado_ano": 700.0,
        "partial": False,
    }
    assert second["saldo_acumulado_ano"] == 200.0
    assert (third["saldo"], third["saldo_acumulado_ano"]) == (1900.0, 1900.0)
    assert data["series"][-1] == {
        "month": "2026-10",
        "entradas": 0.0,
        "saidas": 9000.0,
        "investimentos": 50.0,
        "saldo": -9000.0,
        "saldo_acumulado_ano": -7100.0,
        "partial": True,
    }
    # October's 9000.00 is left out: 900.00 over the 11 closed months.
    assert data["stats"] == {
        "saidas": {
            "avg": 81.82,
            "median": 0.0,
            "min": {"month": "2026-02", "value": 0.0},
            "max": {"month": "2025-12", "value": 500.0},
        }
    }
    assert content["meta"] == {
        "currency": "BRL",
        "period": {"start_date": "2025-11-01", "end_date": "2026-10-31"},
        "reference_date": "2026-10-08",
        "truncated": False,
        "warnings": ["PARTIAL_PERIOD"],
    }
    assert harness.data.calls == [(date(2025, 1, 1), date(2026, 10, 31))]


def test_past_window_keeps_months_without_movement_as_zeros():
    rows = [tx(date(2026, 7, 5), "120.00"), tx(date(2026, 9, 5), "80.00")]
    harness = Harness(FakeUserData(rows))

    content = harness.call_ok({"months": 3, "end_month": "2026-09"})

    series = content["data"]["series"]
    assert months_of(series) == ["2026-07", "2026-08", "2026-09"]
    assert series[1] == {
        "month": "2026-08",
        "entradas": 0.0,
        "saidas": 0.0,
        "investimentos": 0.0,
        "saldo": 0.0,
        "saldo_acumulado_ano": -120.0,
        "partial": False,
    }
    assert not any(point["partial"] for point in series)
    assert content["meta"]["period"] == {
        "start_date": "2026-07-01",
        "end_date": "2026-09-30",
    }
    assert content["meta"]["warnings"] == []
    assert harness.data.calls == [(date(2026, 1, 1), date(2026, 9, 30))]


def test_future_months_are_not_partial_warn_and_stay_out_of_stats():
    rows = [
        tx(date(2026, 8, 5), "10.00"),
        tx(date(2026, 9, 5), "20.00"),
        tx(date(2026, 10, 5), "500.00"),
        tx(date(2026, 11, 5), "1000.00"),
    ]
    harness = Harness(FakeUserData(rows))

    content = harness.call_ok({"months": 5, "end_month": "2026-12"})

    series = content["data"]["series"]
    assert [(p["month"], p["partial"]) for p in series] == [
        ("2026-08", False),
        ("2026-09", False),
        ("2026-10", True),
        ("2026-11", False),
        ("2026-12", False),
    ]
    assert series[3]["saidas"] == 1000.0
    assert content["data"]["stats"] == {
        "saidas": {
            "avg": 15.0,
            "median": 15.0,
            "min": {"month": "2026-08", "value": 10.0},
            "max": {"month": "2026-09", "value": 20.0},
        }
    }
    assert content["meta"]["warnings"] == ["PARTIAL_PERIOD", "INCLUDES_FUTURE"]
    assert content["meta"]["period"]["end_date"] == "2026-12-31"
    assert harness.data.calls == [(date(2026, 1, 1), date(2026, 12, 31))]


def test_one_month_window_of_today_is_partial_without_stats():
    harness = Harness(FakeUserData([tx(date(2026, 10, 2), "40.00")]))

    content = harness.call_ok({"months": 1})

    [point] = content["data"]["series"]
    assert (point["month"], point["partial"], point["saidas"]) == (
        "2026-10",
        True,
        40.0,
    )
    assert content["data"]["stats"] is None
    assert content["meta"]["warnings"] == ["PARTIAL_PERIOD"]


def test_36_month_window_is_loaded_from_january_of_its_first_year():
    harness = Harness(FakeUserData([tx(date(2024, 5, 2), "40.00")]))

    content = harness.call_ok({"months": 36, "end_month": "2026-10"})

    series = content["data"]["series"]
    assert len(series) == 36
    assert (series[0]["month"], series[-1]["month"]) == ("2023-11", "2026-10")
    assert content["meta"]["period"] == {
        "start_date": "2023-11-01",
        "end_date": "2026-10-31",
    }
    assert harness.data.calls == [(date(2023, 1, 1), date(2026, 10, 31))]


def test_window_without_transactions_gives_zeros_no_stats_and_no_data():
    harness = Harness(FakeUserData(skipped=1))

    content = harness.call_ok({"months": 3, "end_month": "2026-09"})

    data = content["data"]
    assert months_of(data["series"]) == ["2026-07", "2026-08", "2026-09"]
    for point in data["series"]:
        assert [
            point[field]
            for field in (
                "entradas",
                "saidas",
                "investimentos",
                "saldo",
                "saldo_acumulado_ano",
            )
        ] == [0.0] * 5
    assert data["stats"] is None
    assert content["meta"]["warnings"] == ["NO_DATA", "SKIPPED_INVALID_ROWS"]


def test_rows_of_an_unknown_type_only_are_no_data():
    harness = Harness(FakeUserData([tx(date(2026, 8, 3), "777.00", 6)]))

    content = harness.call_ok({"months": 3, "end_month": "2026-09"})

    assert content["data"]["stats"] is None
    assert content["data"]["series"][1]["saidas"] == 0.0
    assert content["meta"]["warnings"] == ["NO_DATA"]


def test_empty_category_list_returns_the_totals():
    harness = Harness(FakeUserData([tx(date(2026, 9, 3), "70.00")]))

    content = harness.call_ok(
        {"months": 3, "end_month": "2026-09", "categories": []}
    )

    assert content["data"]["mode"] == "totals"
    assert content["data"]["series"][-1]["saidas"] == 70.0


CATEGORY_ROWS = [
    tx(date(2026, 8, 3), "100.00"),
    tx(date(2026, 9, 3), "250.00"),
    tx(date(2026, 9, 4), "50.00"),
    tx(date(2026, 10, 3), "5000.00"),
    tx(date(2026, 8, 9), "30.00", None),
    tx(date(2026, 9, 9), "4000.00", 2),
    tx(date(2026, 9, 10), "600.00", 5),
    tx(date(2026, 9, 11), "20.00", 3),
    tx(date(2026, 9, 12), "35.00", 4),
]


def series_by_name(content):
    return [(s["category"], s["flow"]) for s in content["data"]["series"]]


def test_category_series_keep_the_order_of_the_names_without_repeats():
    harness = Harness(FakeUserData(CATEGORY_ROWS))

    content = harness.call_ok(
        {"months": 3, "categories": ["mercado", "(sem categoria)", "Mercado"]}
    )

    data = content["data"]
    assert data["mode"] == "categories"
    assert series_by_name(content) == [
        ("Mercado", "saida"),
        ("(sem categoria)", "saida"),
    ]
    mercado, uncategorized = data["series"]
    assert mercado["points"] == [
        {"month": "2026-08", "total": 100.0, "partial": False},
        {"month": "2026-09", "total": 300.0, "partial": False},
        {"month": "2026-10", "total": 5000.0, "partial": True},
    ]
    # The partial October stays out of the statistics.
    assert mercado["stats"] == {
        "avg": 200.0,
        "median": 200.0,
        "min": {"month": "2026-08", "value": 100.0},
        "max": {"month": "2026-09", "value": 300.0},
    }
    assert [p["total"] for p in uncategorized["points"]] == [30.0, 0.0, 0.0]
    assert content["meta"]["warnings"] == ["PARTIAL_PERIOD"]
    assert content["meta"]["period"] == {
        "start_date": "2026-08-01",
        "end_date": "2026-10-31",
    }
    assert harness.data.calls == [(date(2026, 1, 1), date(2026, 10, 31))]


def test_future_months_of_a_category_are_not_partial_and_stay_out_of_stats():
    rows = [
        tx(date(2026, 8, 5), "10.00"),
        tx(date(2026, 9, 5), "20.00"),
        tx(date(2026, 10, 5), "500.00"),
        tx(date(2026, 11, 5), "1000.00"),
    ]
    harness = Harness(FakeUserData(rows))

    content = harness.call_ok(
        {"months": 5, "end_month": "2026-12", "categories": ["Mercado"]}
    )

    [mercado] = content["data"]["series"]
    assert [(p["month"], p["partial"]) for p in mercado["points"]] == [
        ("2026-08", False),
        ("2026-09", False),
        ("2026-10", True),
        ("2026-11", False),
        ("2026-12", False),
    ]
    assert mercado["points"][3]["total"] == 1000.0
    # Only the closed months count: October is partial, the rest is future.
    assert mercado["stats"] == {
        "avg": 15.0,
        "median": 15.0,
        "min": {"month": "2026-08", "value": 10.0},
        "max": {"month": "2026-09", "value": 20.0},
    }
    assert content["meta"]["warnings"] == ["PARTIAL_PERIOD", "INCLUDES_FUTURE"]


def test_name_matching_two_categories_gives_one_series_for_each():
    harness = Harness(FakeUserData(CATEGORY_ROWS))

    content = harness.call_ok(
        {"months": 2, "end_month": "2026-09", "categories": ["Lazer"]}
    )

    assert series_by_name(content) == [("Lazer", "saida"), ("Lázer", "saida")]
    lazer, lazer_accent = content["data"]["series"]
    assert [p["total"] for p in lazer["points"]] == [0.0, 20.0]
    assert [p["total"] for p in lazer_accent["points"]] == [0.0, 35.0]


def test_categories_of_different_flows_come_together():
    harness = Harness(FakeUserData(CATEGORY_ROWS))

    content = harness.call_ok(
        {
            "months": 2,
            "end_month": "2026-09",
            "categories": ["Salário", "Mercado", "tesouro"],
        }
    )

    assert series_by_name(content) == [
        ("Salário", "entrada"),
        ("Mercado", "saida"),
        ("Tesouro", "investimento"),
    ]
    totals = [
        [p["total"] for p in s["points"]] for s in content["data"]["series"]
    ]
    assert totals == [[0.0, 4000.0], [100.0, 300.0], [0.0, 600.0]]


def test_category_of_unknown_type_comes_with_null_flow_and_zeros():
    rows = [*CATEGORY_ROWS, tx(date(2026, 9, 20), "777.00", 6)]
    harness = Harness(FakeUserData(rows))

    content = harness.call_ok(
        {
            "months": 2,
            "end_month": "2026-09",
            "categories": ["Mercado", "Estranha"],
        }
    )

    _, unknown = content["data"]["series"]
    assert (unknown["category"], unknown["flow"]) == ("Estranha", None)
    assert [p["total"] for p in unknown["points"]] == [0.0, 0.0]


def test_no_data_when_only_other_categories_have_rows():
    harness = Harness(FakeUserData(CATEGORY_ROWS))

    content = harness.call_ok(
        {"months": 3, "end_month": "2026-09", "categories": ["Estranha"]}
    )

    [series] = content["data"]["series"]
    assert [p["total"] for p in series["points"]] == [0.0, 0.0, 0.0]
    assert series["stats"] is None
    assert content["meta"]["warnings"] == ["NO_DATA"]


@pytest.mark.parametrize(
    "categories", [["merkado"], ["Mercado", "merkado"]], ids=["alone", "second"]
)
def test_unknown_category_is_refused_before_reading_transactions(categories):
    harness = Harness(FakeUserData(CATEGORY_ROWS))

    _, result = harness.call({"categories": categories})

    text = error_text(result)
    assert text.startswith("UNKNOWN_CATEGORY:")
    assert "merkado" in text
    assert harness.data.calls == []


@pytest.mark.parametrize(
    "arguments",
    [
        {"months": 0},
        {"months": 37},
        {"end_month": "2026-13"},
        {"categories": ["a", "b", "c", "d", "e", "f"]},
    ],
    ids=["months-0", "months-37", "month-13", "six-categories"],
)
def test_arguments_outside_the_schema_are_refused_by_the_sdk(arguments):
    harness = Harness(FakeUserData(CATEGORY_ROWS))

    _, result = harness.call(arguments)

    text = error_text(result)
    assert not text.startswith("UNKNOWN_CATEGORY:")
    assert harness.user_data_requests == 0
    assert harness.data.calls == []


def test_input_schema_publishes_the_three_optional_arguments():
    schema = Harness(FakeUserData()).list_tool().input_schema

    properties = schema["properties"]
    assert properties.keys() == {"months", "end_month", "categories"}
    assert schema.get("required", []) == []
    months = properties["months"]
    assert (months["type"], months["default"]) == ("integer", 12)
    assert (months["minimum"], months["maximum"]) == (1, 36)
    assert months["description"] == "Quantidade de meses na série."
    end_month = properties["end_month"]
    assert end_month["default"] is None
    assert {"type": "null"} in end_month["anyOf"]
    text = next(b for b in end_month["anyOf"] if b.get("type") == "string")
    assert text["pattern"] == r"^\d{4}-(0[1-9]|1[0-2])$"
    assert end_month["description"] == (
        "Último mês da série. Padrão: mês atual."
    )
    categories = properties["categories"]
    assert categories["default"] is None
    array = next(b for b in categories["anyOf"] if b.get("type") == "array")
    assert (array["items"], array["maxItems"]) == ({"type": "string"}, 5)
    assert categories["description"] == (
        "Categorias a detalhar. Omitido, usa os totais."
    )


def test_description_is_the_published_text():
    tool = Harness(FakeUserData()).list_tool()

    assert tool.name == TOOL_NAME
    assert " ".join(tool.description.split()) == PUBLISHED_DESCRIPTION
