"""Recurring expenses and anomalies found on a ledger with planted patterns."""

from datetime import date

import anyio
import jsonschema
import pytest
from mcp import Client

from my_finance_mcp.auth.identity import AuthenticatedUser
from my_finance_mcp.data.rows import LoadedRows
from my_finance_mcp.server.app import build_mcp_server
from my_finance_mcp.server.runtime import ToolRuntime
from my_finance_mcp.server.tools.anomalies import AnomalyTools
from my_finance_mcp.server.tools.recurring import RecurringTools
from tests.unit.patterns_dataset import (
    DECOY_CATEGORIES,
    DECOY_DESCRIPTIONS,
    TODAY,
    build_patterns_dataset,
)

LEVELS = ("baixa", "media", "alta")
THRESHOLDS = (1.5, 2.5, 3.5)
# The window the recurring expenses read with their default arguments.
WINDOW = [(2026, month) for month in range(4, 10)]


class DatasetUserData:
    """Serves the dataset the way the database would, by date."""

    def __init__(self, dataset) -> None:
        self.rows = dataset.rows
        self._categories = dataset.categories

    def transactions_between(self, start: date, end: date) -> LoadedRows:
        rows = tuple(r for r in self.rows if start <= r.date <= end)
        return LoadedRows(rows=rows, skipped=0)

    def first_transaction_date(self) -> date | None:
        return min(row.date for row in self.rows)

    def categories(self):
        return self._categories


class FixedClock:
    def today(self) -> date:
        return TODAY


def call_ok(name: str, arguments: dict) -> dict:
    """The structured content of a success, checked against its schema."""
    data = DatasetUserData(build_patterns_dataset())
    runtime = ToolRuntime(
        FixedClock(),
        schema_check=lambda: None,
        user_data=lambda user_id, cache: data,
        identity=lambda: AuthenticatedUser(user_id=42, jti="j-1"),
    )
    server = build_mcp_server(
        runtime, tool_modules=(RecurringTools(), AnomalyTools())
    )

    async def main():
        async with Client(server) as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            result = await client.call_tool(name, arguments)
            return tools[name], result

    tool, result = anyio.run(main)
    assert result.is_error is False
    jsonschema.validate(result.structured_content, tool.output_schema)
    return result.structured_content


@pytest.fixture(scope="module")
def recurring() -> dict:
    return call_ok("detect_recurring_expenses", {})


@pytest.fixture(scope="module")
def anomalies() -> dict[str, list[dict]]:
    """The anomalies of every month of 2026 so far, at each sensitivity."""
    return {
        level: call_ok(
            "detect_anomalies", {"year": 2026, "sensitivity": level}
        )["data"]["anomalies"]
        for level in LEVELS
    }


def flagged(items: list[dict]) -> set[tuple[str, str, str]]:
    return {(a["month"], a["category"], a["kind"]) for a in items}


def test_every_build_gives_the_same_rows_over_at_least_18_months():
    first, second = build_patterns_dataset(), build_patterns_dataset()

    assert first.rows == second.rows
    assert all(
        date(2025, 1, 1) <= row.date <= date(2026, 10, 31) for row in first.rows
    )
    assert len({(r.date.year, r.date.month) for r in first.rows}) >= 18


def test_recurring_expenses_are_exactly_the_planted_ones(recurring):
    found = {
        item["description"]: (
            item["amount_kind"],
            item["paid_this_month"],
            item["overdue_hint"],
        )
        for item in recurring["data"]["items"]
    }

    assert found == build_patterns_dataset().recurring
    assert recurring["data"]["item_count"] == len(found)


@pytest.mark.parametrize("level", LEVELS)
def test_anomalies_are_exactly_the_planted_ones_at_each_level(anomalies, level):
    expected = build_patterns_dataset().anomalies[level]

    assert flagged(anomalies[level]) == expected


def test_each_level_flags_all_the_level_below_does_and_more(anomalies):
    low, medium, high = (flagged(anomalies[level]) for level in LEVELS)

    assert low <= medium <= high
    assert medium - low
    assert high - medium


def test_no_decoy_becomes_a_recurring_expense_or_an_anomaly(
    recurring, anomalies
):
    rows = build_patterns_dataset().rows
    # Each decoy is in the data, so its absence comes from a rule.
    for description in DECOY_DESCRIPTIONS:
        months = {
            (r.date.year, r.date.month)
            for r in rows
            if r.description == description
        }
        assert len(months & set(WINDOW)) >= 2, description
    for name in DECOY_CATEGORIES:
        assert any(
            r.category_name == name and r.date.year == 2026 for r in rows
        ), name

    descriptions = {item["description"] for item in recurring["data"]["items"]}
    assert descriptions.isdisjoint(DECOY_DESCRIPTIONS)
    for level in LEVELS:
        categories = {a["category"] for a in anomalies[level]}
        assert categories.isdisjoint(DECOY_CATEGORIES), level


def test_flagged_scores_stay_away_from_every_threshold(anomalies):
    scores = [
        a["score"]
        for level in LEVELS
        for a in anomalies[level]
        if a["kind"] == "acima_do_padrao"
    ]

    assert scores
    # The score comes rounded to one place, so 0.05 more keeps the unrounded
    # score at least 0.3 away from each threshold.
    for score in scores:
        assert min(abs(score - k) for k in THRESHOLDS) >= 0.35, score
