"""Output schema of the spending by category tool."""

from pydantic import BaseModel

from my_finance_mcp.domain.category_types import Flow


class CategorySpending(BaseModel):
    category: str
    total: float
    # Share of the flow total; None when the flow total is zero.
    share_pct: float | None
    transaction_count: int
    avg_ticket: float


class SpendingOthers(BaseModel):
    category_count: int
    total: float
    share_pct: float | None


class SpendingByCategoryData(BaseModel):
    flow: Flow
    total: float
    categories: list[CategorySpending]
    # The categories past top_n, summed; None when every category is listed.
    others: SpendingOthers | None
