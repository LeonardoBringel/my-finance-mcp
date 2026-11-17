"""Search of transactions: filters combined with AND, totals, sort and limit."""

from datetime import date
from decimal import Decimal

import pytest

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.categories import CategorySelection
from my_finance_mcp.services.search import SearchFilters, SearchResult, search


def tx(
    id: int,
    value: str,
    description: str | None = "Compra",
    day: date = date(2026, 10, 5),
    category_id: int | None = 1,
    flow: str | None = "saida",
) -> TransactionRow:
    return TransactionRow(
        id=id,
        year=day.year,
        date=day,
        value=Decimal(value),
        description=description,
        category_id=category_id,
        category_name="Restaurante" if category_id else "(sem categoria)",
        category_type=flow,
        flow=flow,
        installment_group=None,
        installment_number=None,
        installment_total=None,
    )


def filters(
    text: str | None = None,
    selection: CategorySelection | None = None,
    min_value: str | None = None,
    max_value: str | None = None,
    flow: str = "saida",
) -> SearchFilters:
    return SearchFilters(
        flow=flow,
        text=text,
        selection=selection,
        min_value=None if min_value is None else Decimal(min_value),
        max_value=None if max_value is None else Decimal(max_value),
    )


def ids(result: SearchResult) -> list[int]:
    return [row.id for row in result.rows]


def test_text_finds_both_ifood_rows_with_their_total_most_recent_first():
    rows = [
        tx(9800, "41.10", "IFOOD *Pedido", date(2026, 10, 2)),
        tx(9812, "58.90", "iFood", date(2026, 10, 5)),
        tx(9805, "200.00", "Atacadão", date(2026, 10, 3)),
    ]

    result = search(rows, filters(text="ifood"), "date_desc", 20)

    assert result.total_count == 2
    assert result.total_value == Decimal("100.00")
    assert ids(result) == [9812, 9800]


def test_row_matching_the_text_outside_the_selected_categories_is_left_out():
    rows = [
        tx(1, "10.00", "iFood", category_id=1),
        tx(2, "10.00", "iFood", category_id=2),
        tx(3, "10.00", "iFood", category_id=None),
    ]
    selection = CategorySelection(frozenset({2}), include_uncategorized=True)

    result = search(
        rows, filters(text="ifood", selection=selection), "date_desc", 20
    )

    assert ids(result) == [3, 2]


def test_value_bounds_are_inclusive_and_combine_with_the_text():
    rows = [
        tx(1, "9.99", "iFood"),
        tx(2, "10.00", "iFood"),
        tx(3, "50.00", "iFood"),
        tx(4, "50.01", "iFood"),
        tx(5, "30.00", "Uber"),
    ]

    result = search(
        rows,
        filters(text="ifood", min_value="10.00", max_value="50.00"),
        "date_desc",
        20,
    )

    assert ids(result) == [3, 2]
    assert result.total_value == Decimal("60.00")


def test_equal_min_and_max_value_keep_only_rows_of_that_value():
    rows = [tx(1, "58.89"), tx(2, "58.90"), tx(3, "58.91"), tx(4, "58.90")]

    result = search(
        rows, filters(min_value="58.90", max_value="58.90"), "date_desc", 20
    )

    assert ids(result) == [4, 2]


def test_text_ignores_case_and_accents():
    rows = [tx(1, "12.00", "Açaí da Esquina"), tx(2, "15.00", "Padaria")]

    result = search(rows, filters(text="acai"), "date_desc", 20)

    assert ids(result) == [1]


@pytest.mark.parametrize("description", [None, "", "   "])
def test_row_without_description_never_matches_a_text(description):
    rows = [tx(1, "12.00", description), tx(2, "15.00", "a")]

    result = search(rows, filters(text="a"), "date_desc", 20)

    assert ids(result) == [2]


def test_blank_text_is_the_same_as_no_text():
    rows = [tx(1, "12.00", None), tx(2, "15.00", "Padaria")]

    result = search(rows, filters(text="  "), "date_desc", 20)

    assert ids(result) == [2, 1]


def test_only_rows_of_the_requested_flow_enter():
    rows = [
        tx(1, "10.00", flow="saida"),
        tx(2, "20.00", flow="entrada"),
        tx(3, "30.00", flow="investimento"),
        # Unknown category type: never part of any flow.
        tx(4, "40.00", flow=None),
    ]

    assert ids(search(rows, filters(flow="entrada"), "date_desc", 20)) == [2]
    assert ids(search(rows, filters(flow="saida"), "date_desc", 20)) == [1]


def test_totals_cover_every_matched_row_not_only_the_returned_ones():
    rows = [tx(i, "1.25") for i in range(1, 81)]

    result = search(rows, filters(), "date_desc", 20)

    assert result.total_count == 80
    assert result.total_value == Decimal("100.00")
    assert len(result.rows) == 20


# Each sort gives a different order; A and C share a date, B and D a value,
# and the input order would settle those ties the other way round.
SORT_ROWS = [
    tx(1, "50.00", day=date(2026, 10, 3)),  # A
    tx(2, "30.00", day=date(2026, 10, 1)),  # B
    tx(3, "10.00", day=date(2026, 10, 3)),  # C
    tx(4, "30.00", day=date(2026, 10, 2)),  # D
]


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        ("date_desc", [3, 1, 4, 2]),
        ("date_asc", [2, 4, 3, 1]),
        ("value_desc", [1, 4, 2, 3]),
        ("value_asc", [3, 4, 2, 1]),
    ],
)
def test_each_sort_orders_as_named_and_ties_go_by_id_descending(sort, expected):
    assert ids(search(SORT_ROWS, filters(), sort, 20)) == expected


def test_nothing_matched_gives_zero_totals_and_no_rows():
    result = search(
        [tx(1, "10.00", "Uber")], filters(text="ifood"), "date_desc", 20
    )

    assert result == SearchResult(
        total_count=0, total_value=Decimal(0), rows=()
    )
