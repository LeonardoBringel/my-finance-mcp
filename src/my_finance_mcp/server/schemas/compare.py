"""Output schema of the period comparison tool."""

from datetime import date
from typing import Literal

from pydantic import BaseModel

from my_finance_mcp.domain.category_types import Flow


class PeriodTotals(BaseModel):
    start_date: date
    end_date: date
    total: float
    days: int
    daily_avg: float


class CategoryComparison(BaseModel):
    category: str
    base: float
    target: float
    delta: float
    # None when the category had nothing in the base period.
    delta_pct: float | None
    status: Literal["new", "gone", "changed"]


class CompareOthers(BaseModel):
    category_count: int
    delta: float


class ComparePeriodsData(BaseModel):
    flow: Flow
    base: PeriodTotals
    target: PeriodTotals
    delta: float
    # Both None when the base period has nothing to compare against.
    delta_pct: float | None
    daily_avg_delta_pct: float | None
    categories: list[CategoryComparison]
    others: CompareOthers | None
