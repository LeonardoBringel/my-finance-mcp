"""Output schema of the anomalies tool."""

from datetime import date
from typing import Literal

from pydantic import BaseModel

from my_finance_mcp.services.anomalies import Sensitivity


class AnomalyBaseline(BaseModel):
    median: float
    months: int  # always the six months before the target month


class AnomalyTransaction(BaseModel):
    date: date
    description: str  # sanitized before it leaves the tool
    value: float


class AnomalyItem(BaseModel):
    month: str
    category: str
    kind: Literal["acima_do_padrao", "gasto_novo"]
    total: float
    baseline: AnomalyBaseline
    excess: float
    # Both None for new spending, which has no baseline to compare with.
    excess_pct: float | None
    score: float | None
    partial: bool
    top_transactions: list[AnomalyTransaction]


class AnomalySkipped(BaseModel):
    insufficient_history: list[str]


class AnomaliesData(BaseModel):
    # Every target month, also those skipped for lack of history.
    analyzed_months: list[str]
    sensitivity: Sensitivity
    anomalies: list[AnomalyItem]
    skipped: AnomalySkipped
