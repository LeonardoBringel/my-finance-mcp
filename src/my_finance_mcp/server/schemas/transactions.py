"""Output schema of the transaction search tool."""

from datetime import date

from pydantic import BaseModel

from my_finance_mcp.domain.category_types import Flow


class TransactionItem(BaseModel):
    id: int
    date: date
    description: str  # sanitized before it leaves the tool
    category: str
    flow: Flow
    value: float
    # "n/N" when the row knows both its number and the installment count.
    installment: str | None


class SearchTransactionsData(BaseModel):
    # Both totals cover every matched row, not only the returned ones.
    total_count: int
    total_value: float
    transactions: list[TransactionItem]
