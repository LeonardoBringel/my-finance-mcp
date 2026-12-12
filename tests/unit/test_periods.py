"""Period validation, days considered and period warnings."""

from datetime import date

import pytest

from my_finance_mcp.domain.errors import ToolInputError
from my_finance_mcp.domain.periods import (
    add_months,
    days_considered,
    history_months,
    month_bounds,
    month_window,
    period_warnings,
    periods_overlap,
    validate_period,
    years_touched,
)

TODAY = date(2026, 10, 8)


def test_start_after_end_is_an_invalid_period():
    with pytest.raises(ToolInputError) as exc_info:
        validate_period(date(2026, 10, 2), date(2026, 10, 1))

    assert exc_info.value.code == "INVALID_PERIOD"
    assert exc_info.value.text == (
        "INVALID_PERIOD: start_date (2026-10-02) é posterior a "
        "end_date (2026-10-01)."
    )


def test_invalid_period_names_the_prefixed_arguments():
    with pytest.raises(ToolInputError) as exc_info:
        validate_period(date(2026, 10, 2), date(2026, 10, 1), prefix="base_")

    assert exc_info.value.text == (
        "INVALID_PERIOD: base_start_date (2026-10-02) é posterior a "
        "base_end_date (2026-10-01)."
    )


@pytest.mark.parametrize(
    ("start", "end"),
    [
        # Exactly 36 calendar months.
        (date(2024, 1, 1), date(2026, 12, 31)),
        (date(2026, 10, 8), date(2026, 10, 8)),
    ],
)
def test_period_up_to_36_months_is_valid(start, end):
    assert validate_period(start, end) is None


def test_period_touching_37_months_is_too_long():
    with pytest.raises(ToolInputError) as exc_info:
        validate_period(date(2024, 1, 15), date(2027, 1, 1))

    assert exc_info.value.code == "PERIOD_TOO_LONG"
    assert exc_info.value.text == (
        "PERIOD_TOO_LONG: O período de start_date a end_date toca 37 meses; "
        "o máximo é 36. Divida a consulta em períodos de até 36 meses."
    )


def test_period_too_long_names_the_prefixed_arguments():
    with pytest.raises(ToolInputError) as exc_info:
        validate_period(date(2024, 1, 15), date(2027, 1, 1), prefix="target_")

    assert exc_info.value.message == (
        "O período de target_start_date a target_end_date toca 37 meses; "
        "o máximo é 36."
    )


@pytest.mark.parametrize(
    ("start", "end", "days", "warnings"),
    [
        # Current month: counts up to today only.
        (
            date(2026, 10, 1),
            date(2026, 10, 31),
            8,
            ("PARTIAL_PERIOD", "INCLUDES_FUTURE"),
        ),
        # Closed month in the past.
        (date(2026, 9, 1), date(2026, 9, 30), 30, ()),
        # Entirely in the future: the whole period counts.
        (date(2026, 11, 1), date(2026, 11, 30), 30, ("INCLUDES_FUTURE",)),
    ],
)
def test_days_considered_and_warnings_around_today(start, end, days, warnings):
    assert days_considered(start, end, TODAY) == days
    assert period_warnings(start, end, TODAY) == warnings


def test_single_day_equal_to_today_counts_one_day():
    assert days_considered(TODAY, TODAY, TODAY) == 1


def test_period_starting_today_and_ending_later_counts_only_today():
    assert days_considered(TODAY, date(2026, 10, 31), TODAY) == 1


def test_leap_day_to_first_of_march_counts_two_days():
    assert days_considered(date(2024, 2, 29), date(2024, 3, 1), TODAY) == 2


def test_period_touching_the_current_month_ending_today_is_partial_only():
    assert period_warnings(date(2026, 9, 15), TODAY, TODAY) == (
        "PARTIAL_PERIOD",
    )


def test_years_touched_includes_every_year_in_between():
    assert years_touched(date(2024, 12, 31), date(2026, 1, 1)) == [
        2024,
        2025,
        2026,
    ]


def test_month_bounds_of_february_in_a_leap_year_ends_on_the_29th():
    assert month_bounds(2028, 2) == (date(2028, 2, 1), date(2028, 2, 29))


def test_month_bounds_of_december_ends_on_the_31st():
    assert month_bounds(2026, 12) == (date(2026, 12, 1), date(2026, 12, 31))


def test_month_window_lists_the_months_ending_at_the_given_one():
    assert month_window(3, 2026, 9) == [(2026, 7), (2026, 8), (2026, 9)]


def test_month_window_crosses_the_year_boundary():
    assert month_window(3, 2026, 2) == [(2025, 12), (2026, 1), (2026, 2)]


def test_month_window_of_36_months_ending_in_october_starts_in_november():
    window = month_window(36, 2026, 10)

    assert len(window) == 36
    assert window[0] == (2023, 11)
    assert window[-1] == (2026, 10)


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        # A single day in common.
        (
            (date(2026, 9, 1), date(2026, 9, 30)),
            (date(2026, 9, 30), date(2026, 10, 31)),
            True,
        ),
        # A period compared with itself.
        (
            (date(2026, 9, 1), date(2026, 9, 30)),
            (date(2026, 9, 1), date(2026, 9, 30)),
            True,
        ),
        # Adjacent periods share no day.
        (
            (date(2026, 8, 1), date(2026, 8, 31)),
            (date(2026, 9, 1), date(2026, 9, 30)),
            False,
        ),
    ],
)
def test_periods_overlap_when_they_share_at_least_one_day(a, b, expected):
    assert periods_overlap(*a, *b) is expected
    assert periods_overlap(*b, *a) is expected


@pytest.mark.parametrize(
    ("month", "delta", "expected"),
    [
        # Going back from January lands in December of the previous year.
        ((2026, 1), -1, (2025, 12)),
        # Going forward from December lands in January of the next year.
        ((2025, 12), 1, (2026, 1)),
        ((2026, 10), -6, (2026, 4)),
        ((2026, 10), 0, (2026, 10)),
    ],
)
def test_add_months_shifts_the_month_across_year_boundaries(
    month, delta, expected
):
    assert add_months(month, delta) == expected


@pytest.mark.parametrize(
    ("first", "reference", "expected"),
    [
        # July counts in full even though the first transaction is on the 28th.
        (date(2026, 7, 28), (2026, 10), 3),
        (date(2026, 8, 1), (2026, 10), 2),
        # November and December of the previous year.
        (date(2025, 11, 30), (2026, 1), 2),
    ],
)
def test_history_months_counts_calendar_months_before_the_reference(
    first, reference, expected
):
    assert history_months(first, reference) == expected


@pytest.mark.parametrize(
    "first",
    [
        None,
        # First transaction inside the reference month.
        date(2026, 10, 1),
        # First transaction after the reference month, also in a later year.
        date(2026, 11, 15),
        date(2027, 2, 1),
    ],
)
def test_history_months_is_zero_without_months_before_the_reference(first):
    assert history_months(first, (2026, 10)) == 0
