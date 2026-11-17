"""Installments still to come match the my-finance list of installments."""

from tests.unit.parity_support import (
    call_tool,
    cents,
    load_golden,
    parity_server,
)

GOLDEN = load_golden()


def test_installment_groups_match_the_my_finance_list_to_the_cent():
    # my-finance names the installments still to come future_*; the tool
    # calls them remaining_*.
    expected = sorted(
        (
            group["description"],
            group["category"],
            group["installment_total"],
            group["current_installment"],
            group["future_count"],
            cents(group["installment_value"]),
            cents(group["future_total_value"]),
        )
        for group in GOLDEN["installments"]
    )
    assert expected

    data = call_tool(parity_server(), "get_installments_overview", {})["data"]

    assert (
        sorted(
            (
                group["description"],
                group["category"],
                group["installment_total"],
                group["current_installment"],
                group["remaining_count"],
                cents(group["installment_value"]),
                cents(group["remaining_total"]),
            )
            for group in data["groups"]
        )
        == expected
    )
    assert data["group_count"] == len(expected)
