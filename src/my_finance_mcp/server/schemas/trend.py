"""Output schema of the monthly trend tool, one shape per mode."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from my_finance_mcp.domain.category_types import Flow


class MonthValue(BaseModel):
    month: str
    value: float


class TrendStats(BaseModel):
    avg: float
    median: float
    min: MonthValue
    max: MonthValue


class TotalsStats(BaseModel):
    saidas: TrendStats


class TotalsPoint(BaseModel):
    month: str
    entradas: float
    saidas: float
    investimentos: float
    saldo: float
    saldo_acumulado_ano: float
    partial: bool


class TotalsTrend(BaseModel):
    mode: Literal["totals"]
    series: list[TotalsPoint]
    # None when no month of the window is closed or there is no data.
    stats: TotalsStats | None


class CategoryPoint(BaseModel):
    month: str
    total: float
    partial: bool


class CategoryTrendSeries(BaseModel):
    category: str
    # None for a category of an unknown type.
    flow: Flow | None
    points: list[CategoryPoint]
    stats: TrendStats | None


class CategoriesTrend(BaseModel):
    mode: Literal["categories"]
    series: list[CategoryTrendSeries]


MonthlyTrendData = Annotated[
    TotalsTrend | CategoriesTrend, Field(discriminator="mode")
]
