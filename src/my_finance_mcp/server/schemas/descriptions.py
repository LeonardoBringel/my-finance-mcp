"""Output schema of the top descriptions tool."""

from datetime import date

from pydantic import BaseModel

from my_finance_mcp.domain.category_types import Flow


class DescriptionItem(BaseModel):
    description: str  # sanitized before it leaves the tool
    categories: list[str]
    total: float
    # Share of the total of the flow and categories asked; None without it.
    share_pct: float | None
    count: int
    avg_value: float
    last_date: date


class DescriptionOthersItem(BaseModel):
    description_count: int
    total: float
    share_pct: float | None


class TopDescriptionsData(BaseModel):
    flow: Flow
    total: float
    descriptions: list[DescriptionItem]
    # The descriptions past top_n, summed; None when every one is listed.
    others: DescriptionOthersItem | None
