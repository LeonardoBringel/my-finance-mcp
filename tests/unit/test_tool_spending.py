"""get_spending_by_category through an in-memory MCP client."""

from datetime import date
from decimal import Decimal

import anyio
import jsonschema
import pytest
from mcp import Client

from my_finance_mcp.auth.identity import AuthenticatedUser
from my_finance_mcp.data.rows import LoadedRows, TransactionRow
from my_finance_mcp.server.app import build_mcp_server
from my_finance_mcp.server.runtime import ToolRuntime
from my_finance_mcp.server.tools.spending import SpendingTools

TOOL_NAME = "get_spending_by_category"
TODAY = date(2026, 10, 8)
SEPTEMBER = {"start_date": "2026-09-01", "end_date": "2026-09-30"}
OCTOBER = {"start_date": "2026-10-01", "end_date": "2026-10-31"}

PUBLISHED_DESCRIPTION = (
    "Mostra quanto foi movimentado por categoria em um período, do maior "
    'para o menor. Use para "onde mais gastei", "de onde veio minha renda", '
    '"quanto investi em cada categoria". share_pct é relativo ao total do '
    "fluxo pedido."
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


def uncategorized(value: str) -> TransactionRow:
    # The repository labels a row without category and counts it as expense.
    return tx(value, None, "(sem categoria)")


# Moradia: 3200.00 in 3 rows; Mercado: 1840.22 in 14 rows.
HOUSING_AND_GROCERIES = (
    tx("1000.00", 1, "Moradia"),
    tx("1000.00", 1, "Moradia"),
    tx("1200.00", 1, "Moradia"),
    *(tx("130.00", 2, "Mercado") for _ in range(13)),
    tx("150.22", 2, "Mercado"),
)


class FakeUserData:
    """Serves fixed rows and records every period it is asked for."""

    def __init__(self, rows=(), skipped=0) -> None:
        self.loaded = LoadedRows(rows=tuple(rows), skipped=skipped)
        self.calls: list[tuple[date, date]] = []

    def transactions_between(self, start: date, end: date) -> LoadedRows:
        self.calls.append((start, end))
        return self.loaded

    def categories(self):
        raise AssertionError("the breakdown must not read categories")

    def category_counts(self):
        raise AssertionError("the breakdown must not read category counts")

    def available_years(self):
        raise AssertionError("the breakdown must not read available years")

    def installments(self):
        raise AssertionError("the breakdown must not read installments")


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
        self.server = build_mcp_server(runtime, tool_modules=(SpendingTools(),))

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


def test_september_expenses_come_largest_first_with_share_and_ticket():
    harness = Harness(FakeUserData(HOUSING_AND_GROCERIES))

    content = harness.call_ok(SEPTEMBER)

    assert content["data"] == {
        "flow": "saida",
        "total": 5040.22,
        "categories": [
            {
                "category": "Moradia",
                "total": 3200.0,
                "share_pct": 63.5,
                "transaction_count": 3,
                "avg_ticket": 1066.67,
            },
            {
                "category": "Mercado",
                "total": 1840.22,
                "share_pct": 36.5,
                "transaction_count": 14,
                "avg_ticket": 131.44,
            },
        ],
        "others": None,
    }
    assert content["meta"] == {
        "currency": "BRL",
        "period": SEPTEMBER,
        "reference_date": "2026-10-08",
        "truncated": False,
        "warnings": [],
    }
    assert harness.data.calls == [(date(2026, 9, 1), date(2026, 9, 30))]


def test_categories_past_top_n_are_summed_into_others_with_their_share():
    # Twelve categories worth 120, 110, ..., 10; the flow total is 780.
    rows = [
        tx(f"{10 * (12 - i)}.00", i, f"Categoria {i:02d}") for i in range(12)
    ]

    data = Harness(FakeUserData(rows)).call_ok({**SEPTEMBER, "top_n": 10})[
        "data"
    ]

    assert len(data["categories"]) == 10
    assert data["categories"][-1]["category"] == "Categoria 09"
    assert data["others"] == {
        "category_count": 2,
        "total": 30.0,
        "share_pct": 3.8,
    }
    assert data["total"] == 780.0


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
def test_categories_with_equal_totals_follow_the_name_order(rows, expected):
    data = Harness(FakeUserData(rows)).call_ok(SEPTEMBER)["data"]

    assert [c["category"] for c in data["categories"]] == expected
    assert [c["total"] for c in data["categories"]] == [50.0, 50.0]


def test_investments_in_a_month_with_only_expenses_return_zeros_and_no_data():
    rows = [*HOUSING_AND_GROCERIES, uncategorized("20.00")]

    content = Harness(FakeUserData(rows)).call_ok(
        {**SEPTEMBER, "flow": "investimento"}
    )

    assert content["data"] == {
        "flow": "investimento",
        "total": 0.0,
        "categories": [],
        "others": None,
    }
    assert content["meta"]["warnings"] == ["NO_DATA"]


@pytest.mark.parametrize(
    ("flow", "expected"),
    [
        ("entrada", [("Salário", 5000.0)]),
        ("investimento", [("Tesouro", 300.0)]),
    ],
)
def test_income_and_investments_take_only_their_rows_and_never_uncategorized(
    flow, expected
):
    rows = [
        tx("100.00", 1, "Mercado"),
        uncategorized("20.00"),
        tx("5000.00", 3, "Salário", "entrada"),
        tx("300.00", 4, "Tesouro", "investimento"),
    ]

    data = Harness(FakeUserData(rows)).call_ok({**SEPTEMBER, "flow": flow})[
        "data"
    ]

    assert data["flow"] == flow
    assert [(c["category"], c["total"]) for c in data["categories"]] == (
        expected
    )
    assert "(sem categoria)" not in str(data)


def test_rows_of_the_flow_that_cancel_out_are_not_reported_as_no_data():
    rows = [tx("80.00", 1, "Loja"), tx("-80.00", 1, "Loja")]

    content = Harness(FakeUserData(rows)).call_ok(SEPTEMBER)

    assert content["data"]["categories"] == []
    assert content["meta"]["warnings"] == []


@pytest.mark.parametrize(
    ("loaded", "warnings"),
    [
        (
            FakeUserData(HOUSING_AND_GROCERIES),
            ["PARTIAL_PERIOD", "INCLUDES_FUTURE"],
        ),
        (
            FakeUserData(HOUSING_AND_GROCERIES, skipped=1),
            ["PARTIAL_PERIOD", "INCLUDES_FUTURE", "SKIPPED_INVALID_ROWS"],
        ),
    ],
    ids=["current-month", "unreadable-row"],
)
def test_current_month_warnings_follow_the_published_order(loaded, warnings):
    content = Harness(loaded).call_ok(OCTOBER)

    assert content["meta"]["warnings"] == warnings
    assert content["meta"]["period"] == OCTOBER


def test_reversed_period_is_refused_before_reading_data():
    harness = Harness(FakeUserData(HOUSING_AND_GROCERIES))

    _, result = harness.call(
        {"start_date": "2026-09-30", "end_date": "2026-09-01"}
    )

    assert error_text(result).startswith("INVALID_PERIOD:")
    assert harness.data.calls == []


def test_period_touching_more_than_36_months_is_refused_before_reading():
    harness = Harness(FakeUserData(HOUSING_AND_GROCERIES))

    _, result = harness.call(
        {"start_date": "2024-01-15", "end_date": "2027-01-01"}
    )

    assert error_text(result).startswith("PERIOD_TOO_LONG:")
    assert harness.data.calls == []


@pytest.mark.parametrize(
    "extra",
    [{"top_n": 0}, {"top_n": 31}, {"flow": "ambos"}],
    ids=["top-n-zero", "top-n-31", "flow-both"],
)
def test_arguments_outside_the_schema_are_refused_by_the_sdk(extra):
    harness = Harness(FakeUserData(HOUSING_AND_GROCERIES))

    _, result = harness.call({**SEPTEMBER, **extra})

    text = error_text(result)
    assert not text.startswith(("INVALID_PERIOD:", "PERIOD_TOO_LONG:"))
    assert harness.user_data_requests == 0
    assert harness.data.calls == []


def test_omitted_flow_and_top_n_default_to_expenses_and_ten():
    rows = [
        *(tx("10.00", i, f"Categoria {i:02d}") for i in range(11)),
        tx("5000.00", 99, "Salário", "entrada"),
    ]

    data = Harness(FakeUserData(rows)).call_ok(SEPTEMBER)["data"]

    assert data["flow"] == "saida"
    assert len(data["categories"]) == 10
    assert data["others"]["category_count"] == 1
    assert data["total"] == 110.0


def test_input_schema_publishes_the_four_arguments():
    tool = Harness(FakeUserData()).list_tool()

    schema = tool.input_schema
    properties = schema["properties"]
    assert list(properties) == ["start_date", "end_date", "flow", "top_n"]
    assert sorted(schema["required"]) == ["end_date", "start_date"]
    start, end = properties["start_date"], properties["end_date"]
    assert (start["type"], start["format"]) == ("string", "date")
    assert (end["type"], end["format"]) == ("string", "date")
    assert start["description"] == "Início do período, inclusivo."
    assert end["description"] == "Fim do período, inclusivo."
    flow = properties["flow"]
    assert sorted(flow["enum"]) == ["entrada", "investimento", "saida"]
    assert flow["default"] == "saida"
    assert flow["description"] == "Fluxo analisado."
    top_n = properties["top_n"]
    assert top_n["type"] == "integer"
    assert (top_n["minimum"], top_n["maximum"]) == (1, 30)
    assert top_n["default"] == 10
    assert top_n["description"] == (
        "Quantas categorias detalhar. As demais são somadas em 'others'."
    )


def test_description_is_the_published_text():
    tool = Harness(FakeUserData()).list_tool()

    assert tool.name == TOOL_NAME
    assert " ".join(tool.description.split()) == PUBLISHED_DESCRIPTION
