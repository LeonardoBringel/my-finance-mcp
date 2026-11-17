"""Output schema of the installments overview tool."""

from pydantic import BaseModel


class InstallmentGroupItem(BaseModel):
    description: str  # sanitized before it leaves the tool
    category: str
    installment_value: float
    installment_total: int
    current_installment: int  # 0 when the first installment is next month
    remaining_count: int
    remaining_total: float
    last_month: str  # YYYY-MM


class ScheduleMonth(BaseModel):
    month: str  # YYYY-MM
    total: float
    group_count: int


class InstallmentsOverviewData(BaseModel):
    remaining_total: float  # every group, also the ones past the list limit
    group_count: int
    groups: list[InstallmentGroupItem]
    schedule: list[ScheduleMonth]
