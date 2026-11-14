"""compare_periods through an in-memory MCP client."""

from datetime import date
from decimal import Decimal

import anyio
import jsonschema
import pytest
from mcp import Client

from my_finance_mcp.auth.identity import AuthenticatedUser
from my_finance_mcp.data.repositories.transactions_repository import (
    SELECT_BY_YEARS,
)
from my_finance_mcp.data.rows import LoadedRows, TransactionRow
from my_finance_mcp.server.app import build_mcp_server
from my_finance_mcp.server.runtime import ToolRuntime
from my_finance_mcp.server.tools.compare import CompareTools
from tests.unit.parity_support import (
    YearFilteringEngine,
    call_tool,
    dataset_user_data,
    load_dataset,
)

TOOL_NAME = "compare_periods"
TODAY = date(2026, 10, 8)
AUGUST = ("2026-08-01", "2026-08-31")
SEPTEMBER = ("2026-09-01", "2026-09-30")
OCTOBER = ("2026-10-01", "2026-10-31")

PUBLISHED_DESCRIPTION = (
    "Compara dois períodos e mostra o que mudou por categoria. O período "
    '"base" é a referência e o "target" é o comparado. Delta = target − base. '
    'Use para "gastei mais que mês passado?", "o que mudou entre o 1º e o 2º '
    'semestre?". Se algum dos períodos for parcial (inclui o mês corrente), '
    "compare pela média diária (daily_avg_delta_pct), não pelo total."
)


def periods(base, target, **extra):
    return {
        "base_start_date": base[0],
        "base_end_date": base[1],
        "target_start_date": target[0],
        "target_end_date": target[1],
        **extra,
    }


def tx(
    day: str,
    value: str,
    category_id: int | None = 1,
    category_name: str = "Mercado",
    flow: str | None = "saida",
) -> TransactionRow:
    return TransactionRow(
        id=1,
        year=2026,
        date=date.fromisoformat(day),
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


# August adds up to 7900.00 and September to 8732.41.
AUGUST_TO_SEPTEMBER = (
    tx("2026-08-05", "300.00", 1, "Lazer"),
    tx("2026-08-10", "210.00", 2, "Farmácia"),
    tx("2026-08-12", "7390.00", 4, "Moradia"),
    tx("2026-09-05", "980.00", 1, "Lazer"),
    tx("2026-09-10", "450.00", 3, "Viagem"),
    tx("2026-09-12", "7302.41", 4, "Moradia"),
)


class FakeUserData:
    """Serves the rows of each requested period and records the periods."""

    def __init__(self, rows=(), skipped=None) -> None:
        self.rows = tuple(rows)
        # Unreadable rows per requested (start, end).
        self.skipped = skipped or {}
        self.calls: list[tuple[date, date]] = []

    def transactions_between(self, start: date, end: date) -> LoadedRows:
        self.calls.append((start, end))
        return LoadedRows(
            rows=tuple(r for r in self.rows if start <= r.date <= end),
            skipped=self.skipped.get((start, end), 0),
        )

    def categories(self):
        raise AssertionError("the comparison must not read categories")

    def category_counts(self):
        raise AssertionError("the comparison must not read category counts")

    def available_years(self):
        raise AssertionError("the comparison must not read available years")

    def installments(self):
        raise AssertionError("the comparison must not read installments")


class FixedClock:
    def __init__(self, today: date = TODAY) -> None:
        self._today = today

    def today(self) -> date:
        return self._today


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
        self.server = build_mcp_server(runtime, tool_modules=(CompareTools(),))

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


def test_august_to_september_shows_totals_daily_averages_and_categories():
    harness = Harness(FakeUserData(AUGUST_TO_SEPTEMBER))

    content = harness.call_ok(periods(AUGUST, SEPTEMBER, top_n=3))

    assert content["data"] == {
        "flow": "saida",
        "base": {
            "start_date": "2026-08-01",
            "end_date": "2026-08-31",
            "total": 7900.0,
            "days": 31,
            "daily_avg": 254.84,
        },
        "target": {
            "start_date": "2026-09-01",
            "end_date": "2026-09-30",
            "total": 8732.41,
            "days": 30,
            "daily_avg": 291.08,
        },
        "delta": 832.41,
        "delta_pct": 10.5,
        "daily_avg_delta_pct": 14.2,
        "categories": [
            {
                "category": "Lazer",
                "base": 300.0,
                "target": 980.0,
                "delta": 680.0,
                "delta_pct": 226.7,
                "status": "changed",
            },
            {
                "category": "Viagem",
                "base": 0.0,
                "target": 450.0,
                "delta": 450.0,
                "delta_pct": None,
                "status": "new",
            },
            {
                "category": "Farmácia",
                "base": 210.0,
                "target": 0.0,
                "delta": -210.0,
                "delta_pct": -100.0,
                "status": "gone",
            },
        ],
        "others": {"category_count": 1, "delta": -87.59},
    }
    # Two periods have no single period to report.
    assert content["meta"] == {
        "currency": "BRL",
        "reference_date": "2026-10-08",
        "truncated": False,
        "warnings": [],
    }
    assert harness.data.calls == [
        (date(2026, 8, 1), date(2026, 8, 31)),
        (date(2026, 9, 1), date(2026, 9, 30)),
    ]


def test_daily_average_change_uses_the_unrounded_averages():
    # 1.00 over three days is 0.3333... a day and 0.335 in one day is 0.335:
    # a 0.5% change, while the rounded 0.33 and 0.34 would give 3.0%.
    rows = [tx("2026-09-01", "1.00"), tx("2026-09-10", "0.335")]

    data = Harness(FakeUserData(rows)).call_ok(
        periods(("2026-09-01", "2026-09-03"), ("2026-09-10", "2026-09-10"))
    )["data"]

    assert (data["base"]["daily_avg"], data["target"]["daily_avg"]) == (
        0.33,
        0.34,
    )
    assert data["daily_avg_delta_pct"] == 0.5


def test_empty_base_leaves_every_percentage_without_a_base_null():
    rows = [tx("2026-09-10", "450.00", 3, "Viagem")]

    data = Harness(FakeUserData(rows)).call_ok(periods(AUGUST, SEPTEMBER))[
        "data"
    ]

    assert (data["base"]["total"], data["base"]["daily_avg"]) == (0.0, 0.0)
    assert data["delta"] == 450.0
    assert data["delta_pct"] is None
    assert data["daily_avg_delta_pct"] is None
    assert data["categories"] == [
        {
            "category": "Viagem",
            "base": 0.0,
            "target": 450.0,
            "delta": 450.0,
            "delta_pct": None,
            "status": "new",
        }
    ]


@pytest.mark.parametrize(
    ("base", "target", "current_side"),
    [(SEPTEMBER, OCTOBER, "target"), (OCTOBER, SEPTEMBER, "base")],
    ids=["target", "base"],
)
def test_either_period_in_the_current_month_is_partial_and_includes_future(
    base, target, current_side
):
    harness = Harness(FakeUserData(AUGUST_TO_SEPTEMBER))

    content = harness.call_ok(periods(base, target))

    assert content["meta"]["warnings"] == ["PARTIAL_PERIOD", "INCLUDES_FUTURE"]
    assert content["data"][current_side]["days"] == 8


def test_periods_sharing_one_day_are_flagged_as_overlapping():
    harness = Harness(FakeUserData(AUGUST_TO_SEPTEMBER))

    content = harness.call_ok(
        periods(("2026-08-01", "2026-09-01"), ("2026-09-01", "2026-09-30"))
    )

    assert content["meta"]["warnings"] == ["OVERLAPPING_PERIODS"]


def test_period_compared_with_itself_has_no_change_and_overlaps():
    rows = [
        tx("2026-09-05", "120.00", 1, "Mercado"),
        tx("2026-09-06", "50.00", 2, "Lazer"),
    ]

    content = Harness(FakeUserData(rows)).call_ok(periods(SEPTEMBER, SEPTEMBER))

    data = content["data"]
    assert data["delta"] == 0.0
    assert data["delta_pct"] == 0.0
    assert [
        (c["category"], c["delta"], c["status"]) for c in data["categories"]
    ] == [("Lazer", 0.0, "changed"), ("Mercado", 0.0, "changed")]
    assert content["meta"]["warnings"] == ["OVERLAPPING_PERIODS"]


@pytest.mark.parametrize(
    ("base", "target", "code", "names"),
    [
        (
            ("2026-08-31", "2026-08-01"),
            SEPTEMBER,
            "INVALID_PERIOD:",
            ("base_start_date", "base_end_date"),
        ),
        (
            AUGUST,
            ("2026-09-30", "2026-09-01"),
            "INVALID_PERIOD:",
            ("target_start_date", "target_end_date"),
        ),
        (
            ("2023-08-01", "2026-08-31"),
            SEPTEMBER,
            "PERIOD_TOO_LONG:",
            ("base_start_date", "base_end_date"),
        ),
        (
            AUGUST,
            ("2023-09-01", "2026-09-30"),
            "PERIOD_TOO_LONG:",
            ("target_start_date", "target_end_date"),
        ),
        # Both wrong: the base error comes first.
        (
            ("2026-08-31", "2026-08-01"),
            ("2023-09-01", "2026-09-30"),
            "INVALID_PERIOD:",
            ("base_start_date", "base_end_date"),
        ),
    ],
    ids=[
        "base-reversed",
        "target-reversed",
        "base-too-long",
        "target-too-long",
        "both-wrong",
    ],
)
def test_invalid_period_is_refused_naming_it_before_reading_data(
    base, target, code, names
):
    harness = Harness(FakeUserData(AUGUST_TO_SEPTEMBER))

    _, result = harness.call(periods(base, target))

    text = error_text(result)
    assert text.startswith(code)
    for name in names:
        assert name in text
    other = "target_" if names[0].startswith("base_") else "base_"
    assert other not in text
    assert harness.data.calls == []


def test_without_rows_of_the_flow_returns_zeros_and_no_data():
    content = Harness(FakeUserData(AUGUST_TO_SEPTEMBER)).call_ok(
        periods(AUGUST, SEPTEMBER, flow="investimento")
    )

    data = content["data"]
    assert data["flow"] == "investimento"
    assert (data["base"]["total"], data["base"]["daily_avg"]) == (0.0, 0.0)
    assert (data["target"]["total"], data["target"]["daily_avg"]) == (
        0.0,
        0.0,
    )
    assert data["delta"] == 0.0
    assert data["delta_pct"] is None
    assert data["daily_avg_delta_pct"] is None
    assert data["categories"] == []
    assert data["others"] is None
    assert content["meta"]["warnings"] == ["NO_DATA"]


@pytest.mark.parametrize(
    "skipped",
    [
        {(date(2026, 8, 1), date(2026, 8, 31)): 1},
        {(date(2026, 9, 1), date(2026, 9, 30)): 2},
    ],
    ids=["base-load", "target-load"],
)
def test_unreadable_rows_in_either_load_are_reported(skipped):
    harness = Harness(FakeUserData(AUGUST_TO_SEPTEMBER, skipped))

    content = harness.call_ok(periods(AUGUST, SEPTEMBER))

    assert "period" not in content["meta"]
    assert content["meta"]["warnings"] == ["SKIPPED_INVALID_ROWS"]


def test_omitted_flow_and_top_n_compare_expenses_with_ten_categories():
    rows = [
        tx("2026-09-10", str(n * 10), n, f"Categoria {n:02d}")
        for n in range(1, 13)
    ] + [tx("2026-09-10", "5000.00", 99, "Salário", "entrada")]

    data = Harness(FakeUserData(rows)).call_ok(periods(AUGUST, SEPTEMBER))[
        "data"
    ]

    assert data["flow"] == "saida"
    assert data["target"]["total"] == 780.0
    assert len(data["categories"]) == 10
    assert data["others"] == {"category_count": 2, "delta": 30.0}


@pytest.mark.parametrize(
    "extra",
    [{"top_n": 0}, {"top_n": 31}, {"flow": "ambos"}],
    ids=["top-n-0", "top-n-31", "flow-ambos"],
)
def test_arguments_out_of_the_schema_are_refused_by_the_sdk(extra):
    harness = Harness(FakeUserData(AUGUST_TO_SEPTEMBER))

    _, result = harness.call(periods(AUGUST, SEPTEMBER, **extra))

    assert result.is_error is True
    assert harness.user_data_requests == 0


@pytest.mark.parametrize(
    ("base", "target", "years_read"),
    [
        (AUGUST, SEPTEMBER, [[2026]]),
        # The target adds 2026 but reuses the 2025 the base already read.
        (
            ("2025-12-01", "2025-12-31"),
            ("2025-12-15", "2026-01-15"),
            [[2025], [2026]],
        ),
    ],
    ids=["same-year", "shared-year"],
)
def test_each_year_is_read_once_per_call(base, target, years_read):
    dataset = load_dataset()
    engine = YearFilteringEngine(dataset)
    runtime = ToolRuntime(
        FixedClock(dataset.reference_date),
        schema_check=lambda: None,
        user_data=lambda user_id, cache: dataset_user_data(cache, engine),
        identity=lambda: AuthenticatedUser(user_id=dataset.user_id, jti="j"),
    )
    server = build_mcp_server(runtime, tool_modules=(CompareTools(),))

    call_tool(server, TOOL_NAME, periods(base, target))

    assert engine.queries() == [
        (SELECT_BY_YEARS, {"user_id": dataset.user_id, "years": years})
        for years in years_read
    ]


def test_input_schema_takes_four_required_dates_flow_and_top_n():
    tool = Harness(FakeUserData()).list_tool()

    schema = tool.input_schema
    properties = schema["properties"]
    assert sorted(schema["required"]) == [
        "base_end_date",
        "base_start_date",
        "target_end_date",
        "target_start_date",
    ]
    assert list(properties) == [
        "base_start_date",
        "base_end_date",
        "target_start_date",
        "target_end_date",
        "flow",
        "top_n",
    ]
    descriptions = {
        "base_start_date": (
            "Início do período base (a referência, geralmente o mais antigo)."
        ),
        "base_end_date": "Fim do período base, inclusivo.",
        "target_start_date": "Início do período comparado.",
        "target_end_date": "Fim do período comparado, inclusivo.",
    }
    for name, description in descriptions.items():
        date_arg = properties[name]
        assert (date_arg["type"], date_arg["format"]) == ("string", "date")
        assert date_arg["description"] == description
    flow, top_n = properties["flow"], properties["top_n"]
    assert flow["enum"] == ["saida", "entrada", "investimento"]
    assert flow["default"] == "saida"
    assert flow["description"] == "Fluxo comparado."
    assert (top_n["type"], top_n["minimum"], top_n["maximum"]) == (
        "integer",
        1,
        30,
    )
    assert top_n["default"] == 10
    assert top_n["description"] == (
        "Quantas categorias detalhar, pela maior variação absoluta."
    )


def test_description_is_the_published_text():
    tool = Harness(FakeUserData()).list_tool()

    assert tool.name == TOOL_NAME
    assert " ".join(tool.description.split()) == PUBLISHED_DESCRIPTION
