"""Output schema of the recurring expenses tool."""

from typing import Literal

from pydantic import BaseModel


class RecurringWindow(BaseModel):
    start_month: str
    end_month: str
    months: int


class RecurringAmount(BaseModel):
    avg: float
    min: float
    max: float
    last: float  # total of the latest month the description appeared in


class RecurringItemOut(BaseModel):
    description: str  # sanitized before it leaves the tool
    category: str
    months_seen: int
    amount: RecurringAmount
    amount_kind: Literal["fixo", "variavel"]
    typical_day: int
    paid_this_month: bool
    overdue_hint: bool
    last_vs_avg_pct: float | None  # None when the average is zero


class RecurringExpensesData(BaseModel):
    window: RecurringWindow
    # Sum of the averages of every recurring item, also the ones not listed.
    monthly_recurring_estimate: float
    item_count: int
    items: list[RecurringItemOut]
