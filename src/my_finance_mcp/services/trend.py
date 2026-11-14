"""Monthly series of the dashboard totals."""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from my_finance_mcp.data.rows import TransactionRow
from my_finance_mcp.domain.category_types import Flow


@dataclass(frozen=True)
class MonthTotals:
    month: tuple[int, int]
    entradas: Decimal
    saidas: Decimal
    investimentos: Decimal
    # Sum of the balances from January of the same year up to this month.
    saldo_acumulado_ano: Decimal
    partial: bool  # the month of today
    future: bool  # after the month of today

    @property
    def saldo(self) -> Decimal:
        # Investments are a separate total and never reduce the balance.
        return self.entradas - self.saidas


def monthly_totals(
    rows: Iterable[TransactionRow],
    window: Sequence[tuple[int, int]],
    today: date,
) -> list[MonthTotals]:
    """Totals of each month of the window, in the window's order.

    The year-to-date balance restarts every January, so the rows must start on
    January 1st of the first year in the window, even before the window
    itself. Rows without a known flow stay out of every total.
    """
    totals: defaultdict[tuple[int, int, Flow], Decimal] = defaultdict(Decimal)
    for row in rows:
        if row.flow is not None:
            totals[(row.date.year, row.date.month, row.flow)] += row.value

    def balance(year: int, month: int) -> Decimal:
        return totals[(year, month, "entrada")] - totals[(year, month, "saida")]

    current = (today.year, today.month)
    return [
        MonthTotals(
            month=(year, month),
            entradas=totals[(year, month, "entrada")],
            saidas=totals[(year, month, "saida")],
            investimentos=totals[(year, month, "investimento")],
            saldo_acumulado_ano=sum(
                (balance(year, m) for m in range(1, month + 1)), Decimal(0)
            ),
            partial=(year, month) == current,
            future=(year, month) > current,
        )
        for year, month in window
    ]
