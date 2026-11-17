"""Totals of one flow grouped by description, largest first."""

from datetime import date
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.categories import CategorySelection
from my_finance_mcp.services.descriptions import (
    DescriptionOthers,
    DescriptionRanking,
    DescriptionTotal,
    top_descriptions,
)

NAMES = {
    1: "Mercado",
    2: "Padaria",
    3: "Salário",
    4: "",
    5: "Água",
    6: "Estranha",
}
# Category 6 has a type my-finance does not know, so it has no flow.
FLOWS = {1: "saida", 2: "saida", 3: "entrada", 4: "saida", 5: "saida", 6: None}


def tx(
    description: str | None,
    value: str,
    day: int = 10,
    category_id: int | None = 1,
) -> TransactionRow:
    if category_id is None:
        name, flow = "(sem categoria)", "saida"
    else:
        name, flow = NAMES[category_id], FLOWS[category_id]
    return TransactionRow(
        id=1,
        year=2026,
        date=date(2026, 9, day),
        value=Decimal(value),
        description=description,
        category_id=category_id,
        category_name=name,
        category_type=flow,
        flow=flow,
        installment_group=None,
        installment_number=None,
        installment_total=None,
    )


def keys(ranking: DescriptionRanking) -> list[str]:
    return [entry.key for entry in ranking.entries]


def test_september_groceries_come_largest_first_with_counts_and_last_date():
    rows = [
        tx("Padaria", "30.00", 1),
        tx("Atacadão", "230.00", 3),
        tx(None, "40.00", 14),
        tx("Atacadão", "230.00", 10),
        tx("", "40.00", 2),
        tx("Atacadão", "230.05", 27),
        tx("   ", "40.00", 5),
        tx("Padaria", "30.00", 8),
        tx("Atacadão", "230.05", 20),
        # Other flows stay out of an expense ranking.
        tx("Salário", "5000.00", 5, category_id=3),
        tx("Estranha", "999.00", 6, category_id=6),
    ]

    ranking = top_descriptions(rows, "saida", None, 10)

    assert ranking == DescriptionRanking(
        total=Decimal("1100.10"),
        entries=(
            DescriptionTotal(
                "Atacadão",
                ("Mercado",),
                Decimal("920.10"),
                4,
                date(2026, 9, 27),
            ),
            DescriptionTotal(
                "(sem descrição)",
                ("Mercado",),
                Decimal("120.00"),
                3,
                date(2026, 9, 14),
            ),
            DescriptionTotal(
                "Padaria", ("Mercado",), Decimal("60.00"), 2, date(2026, 9, 8)
            ),
        ),
        others=None,
        has_data=True,
    )


def test_case_keeps_descriptions_apart_but_outer_spaces_do_not():
    rows = [
        tx("Atacadão", "30.00"),
        tx(" Atacadão ", "20.00"),
        tx("atacadão", "10.00"),
    ]

    ranking = top_descriptions(rows, "saida", None, 10)

    assert [(e.key, e.total, e.count) for e in ranking.entries] == [
        ("Atacadão", Decimal("50.00"), 2),
        ("atacadão", Decimal("10.00"), 1),
    ]


def test_categories_of_a_description_are_listed_once_in_name_order():
    rows = [
        tx("Pão", "10.00", category_id=2),
        tx("Pão", "10.00", category_id=1),
        tx("Pão", "10.00", category_id=2),
        # By code point "Água" would come last; by name it comes first.
        tx("Pão", "10.00", category_id=5),
    ]

    [entry] = top_descriptions(rows, "saida", None, 10).entries

    assert entry.categories == ("Água", "Mercado", "Padaria")


def test_unnamed_and_missing_categories_get_their_labels():
    rows = [
        tx("Pão", "10.00", category_id=4),
        tx("Pão", "10.00", category_id=None),
    ]

    [entry] = top_descriptions(rows, "saida", None, 10).entries

    assert entry.categories == ("(sem categoria)", "(sem nome)")


def test_equal_totals_follow_the_normalized_then_the_original_description():
    # Code point order alone gives agua, banca, Água; the input order gives
    # Água before agua.
    rows = [tx("Água", "10.00"), tx("banca", "10.00"), tx("agua", "10.00")]

    ranking = top_descriptions(rows, "saida", None, 10)

    assert keys(ranking) == ["agua", "Água", "banca"]


def test_selection_keeps_only_its_categories_also_in_the_total():
    rows = [
        tx("Atacadão", "100.00", category_id=1),
        tx("Pão", "20.00", category_id=2),
        tx("Pão", "5.00", category_id=None),
    ]
    selection = CategorySelection(frozenset({2}), include_uncategorized=True)

    ranking = top_descriptions(rows, "saida", selection, 10)

    assert keys(ranking) == ["Pão"]
    assert ranking.total == Decimal("25.00")
    assert ranking.entries[0].categories == ("(sem categoria)", "Padaria")


def test_descriptions_beyond_top_n_are_summed_into_others():
    # Twelve descriptions worth 120, 110, ..., 10.
    rows = [tx(f"Loja {i:02d}", f"{10 * (12 - i)}.00") for i in range(12)]

    ranking = top_descriptions(rows, "saida", None, 10)

    assert keys(ranking) == [f"Loja {i:02d}" for i in range(10)]
    assert ranking.others == DescriptionOthers(
        description_count=2, total=Decimal("30.00")
    )
    assert ranking.total == Decimal("780.00")


def test_all_descriptions_fitting_in_top_n_leave_others_empty():
    rows = [tx("Loja A", "10.00"), tx("Loja B", "20.00")]

    ranking = top_descriptions(rows, "saida", None, 2)

    assert len(ranking.entries) == 2
    assert ranking.others is None


def test_no_row_of_the_flow_after_the_filter_has_no_data():
    rows = [
        tx("Atacadão", "100.00", category_id=1),
        tx("Salário", "5000.00", category_id=3),
    ]
    selection = CategorySelection(frozenset({3}), include_uncategorized=False)

    ranking = top_descriptions(rows, "saida", selection, 10)

    assert ranking == DescriptionRanking(
        total=Decimal(0), entries=(), others=None, has_data=False
    )
