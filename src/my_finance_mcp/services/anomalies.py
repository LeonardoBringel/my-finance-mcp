"""Expense categories that spent well above their own recent pattern.

Each category of a target month is compared with the median of its six
previous months. The spread is the median absolute deviation, so one odd
month in the baseline does not hide or invent an anomaly.
"""

import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.categories import CategorySelection, normalize_name
from my_finance_mcp.domain.category_types import display_name
from my_finance_mcp.domain.periods import (
    add_months,
    history_months,
    month_window,
)

Month = tuple[int, int]  # (year, month)
Sensitivity = Literal["baixa", "media", "alta"]
AnomalyKind = Literal["acima_do_padrao", "gasto_novo"]

# The minimum score of each sensitivity: the lower, the more is flagged.
THRESHOLDS: dict[Sensitivity, Decimal] = {
    "baixa": Decimal("3.5"),
    "media": Decimal("2.5"),
    "alta": Decimal("1.5"),
}

BASELINE_MONTHS = 6
MIN_HISTORY_MONTHS = 3
TOP_ROWS = 3

# 1.4826 x MAD estimates the standard deviation of normal data. The two
# floors keep a very regular category from scoring high on a small change.
_MAD_SCALE = Decimal("1.4826")
_MEDIAN_FLOOR = Decimal("0.1")
_MIN_SCALE = Decimal(20)
# A high score alone is not enough: the excess must also matter in reais
# and against the usual spending of the category.
_MIN_EXCESS = Decimal(50)
_MIN_EXCESS_SHARE = Decimal("0.3")
_NEW_SPENDING_MIN = Decimal(100)

_Cell = tuple[int | None, Month]  # (category id, month)


@dataclass(frozen=True)
class Anomaly:
    month: Month
    category_key: int | None  # the category id; None without a category
    category: str  # name to show
    kind: AnomalyKind
    total: Decimal
    median: Decimal
    excess: Decimal
    score: Decimal | None  # unrounded; None for new spending
    partial: bool  # the month of today, counted up to today
    top: tuple[TransactionRow, ...]  # the largest rows of the month


@dataclass(frozen=True)
class AnomalyReport:
    anomalies: tuple[Anomaly, ...]  # every anomaly, in display order
    skipped: tuple[str, ...]  # names without enough history, once each
    user_history_short: bool  # some target month was not analyzed
    has_data: bool  # some expense row in a target month


def _largest_first(row: TransactionRow) -> tuple:
    """Sort key of the evidence rows: value, then newest, then highest id."""
    return (-row.value, -row.date.toordinal(), -row.id)


def _display_order(anomaly: Anomaly) -> tuple:
    """Sort key of the anomalies; ids only break ties of equal names."""
    key = anomaly.category_key
    return (
        -anomaly.excess,
        anomaly.month,
        normalize_name(anomaly.category),
        anomaly.category,
        -1 if key is None else key,
    )


def _scale(base: Sequence[Decimal], median: Decimal) -> Decimal:
    """Spread of the baseline, never below its floors."""
    mad = statistics.median(abs(value - median) for value in base)
    return max(_MAD_SCALE * mad, median * _MEDIAN_FLOOR, _MIN_SCALE)


def detect_anomalies(
    rows: Iterable[TransactionRow],
    targets: Sequence[Month],
    today: date,
    first_date: date | None,
    selection: CategorySelection | None,
    sensitivity: Sensitivity,
) -> AnomalyReport:
    """Categories of each target month that spent above their baseline.

    Installments count in the totals, and the month of today counts only
    its rows up to today. A target month with less than three months of
    user history is not analyzed.

    Args:
        rows: the expense rows of the targets and their six months before.
        targets: the months to analyze.
        today: rows after it are left out.
        first_date: the first transaction of the user, of any flow.
        selection: the categories to analyze; None analyzes all.
        sensitivity: picks the minimum score.

    Returns:
        Every anomaly, already ordered, and the skipped category names.
    """
    by_cell: dict[_Cell, list[TransactionRow]] = {}
    names: dict[int | None, str] = {}
    for row in rows:
        if row.flow != "saida" or row.date > today:
            continue
        if selection is not None and not selection.includes(row.category_id):
            continue
        cell = (row.category_id, (row.date.year, row.date.month))
        by_cell.setdefault(cell, []).append(row)
        names[row.category_id] = display_name(row.category_name)
    totals = {
        cell: sum((row.value for row in cell_rows), Decimal(0))
        for cell, cell_rows in by_cell.items()
    }

    threshold = THRESHOLDS[sensitivity]
    current = (today.year, today.month)
    anomalies: list[Anomaly] = []
    # A dict keeps the names once each in a fixed order, unlike a set whose
    # order changes between runs, so the final sort never depends on chance.
    skipped: dict[str, None] = {}
    user_history_short = False
    for month in targets:
        spent = [
            key
            for (key, m), total in totals.items()
            if m == month and total > 0
        ]
        if history_months(first_date, month) < MIN_HISTORY_MONTHS:
            user_history_short = True
            skipped.update((names[key], None) for key in spent)
            continue
        base_months = month_window(BASELINE_MONTHS, *add_months(month, -1))
        for key in spent:
            total = totals[(key, month)]
            base = [totals.get((key, m), Decimal(0)) for m in base_months]
            median = statistics.median(base)
            seen = [m for m in base_months if (key, m) in by_cell]
            category_history = (
                history_months(date(*seen[0], 1), month) if seen else 0
            )
            score: Decimal | None
            if median == 0 and total >= _NEW_SPENDING_MIN:
                kind: AnomalyKind = "gasto_novo"
                excess, score = total, None
            elif category_history < MIN_HISTORY_MONTHS:
                skipped[names[key]] = None
                continue
            elif median == 0:
                continue
            else:
                kind = "acima_do_padrao"
                excess = total - median
                score = excess / _scale(base, median)
                if not (
                    score >= threshold
                    and excess >= _MIN_EXCESS
                    and excess >= median * _MIN_EXCESS_SHARE
                ):
                    continue
            top = sorted(by_cell[(key, month)], key=_largest_first)
            anomalies.append(
                Anomaly(
                    month=month,
                    category_key=key,
                    category=names[key],
                    kind=kind,
                    total=total,
                    median=median,
                    excess=excess,
                    score=score,
                    partial=month == current,
                    top=tuple(top[:TOP_ROWS]),
                )
            )

    anomalies.sort(key=_display_order)
    target_months = set(targets)
    return AnomalyReport(
        anomalies=tuple(anomalies),
        skipped=tuple(sorted(skipped, key=lambda n: (normalize_name(n), n))),
        user_history_short=user_history_short,
        has_data=any(m in target_months for _, m in by_cell),
    )
