"""The get_spending_by_category tool: totals of one flow per category."""

from dataclasses import dataclass
from datetime import date
from typing import Annotated

from pydantic import Field

from my_finance_mcp.domain.category_types import Flow
from my_finance_mcp.domain.money import pct, to_output
from my_finance_mcp.domain.periods import period_warnings, validate_period
from my_finance_mcp.server.runtime import CallContext, ToolOutput, ToolRuntime
from my_finance_mcp.server.schemas.envelope import (
    Period,
    ToolResult,
    WarningCode,
    ordered_warnings,
)
from my_finance_mcp.server.schemas.spending import (
    CategorySpending,
    SpendingByCategoryData,
    SpendingOthers,
)
from my_finance_mcp.server.tools._types import EndDate, StartDate
from my_finance_mcp.services.spending import spending_by_category

TOOL_NAME = "get_spending_by_category"

SpendingFlow = Annotated[Flow, Field(description="Fluxo analisado.")]
TopN = Annotated[
    int,
    Field(
        ge=1,
        le=30,
        description=(
            "Quantas categorias detalhar. As demais são somadas em 'others'."
        ),
    ),
]


@dataclass(frozen=True)
class SpendingArgs:
    start_date: date
    end_date: date
    flow: Flow
    top_n: int


def spending_handler(
    ctx: CallContext, args: SpendingArgs
) -> ToolOutput[SpendingByCategoryData]:
    start, end = args.start_date, args.end_date
    validate_period(start, end)
    loaded = ctx.data.transactions_between(start, end)
    breakdown = spending_by_category(loaded.rows, args.flow, args.top_n)
    total = breakdown.total
    has_data = any(row.flow == args.flow for row in loaded.rows)
    no_data: tuple[WarningCode, ...] = () if has_data else ("NO_DATA",)
    others = breakdown.others
    data = SpendingByCategoryData(
        flow=args.flow,
        total=to_output(total),
        categories=[
            CategorySpending(
                category=entry.name,
                total=to_output(entry.total),
                share_pct=pct(entry.total, total),
                transaction_count=entry.count,
                avg_ticket=to_output(entry.total / entry.count),
            )
            for entry in breakdown.entries
        ],
        others=(
            SpendingOthers(
                category_count=others.category_count,
                total=to_output(others.total),
                share_pct=pct(others.total, total),
            )
            if others
            else None
        ),
    )
    warnings = ordered_warnings(
        [*no_data, *period_warnings(start, end, ctx.today), *loaded.warnings]
    )
    return ToolOutput(
        data=data,
        warnings=warnings,
        period=Period(start_date=start, end_date=end),
    )


class SpendingTools:
    def register(self, finance_tool, runtime: ToolRuntime) -> None:
        @finance_tool
        def get_spending_by_category(
            start_date: StartDate,
            end_date: EndDate,
            flow: SpendingFlow = "saida",
            top_n: TopN = 10,
        ) -> ToolResult[SpendingByCategoryData]:
            """Mostra quanto foi movimentado por categoria em um período, do
            maior para o menor. Use para "onde mais gastei", "de onde veio
            minha renda", "quanto investi em cada categoria". share_pct é
            relativo ao total do fluxo pedido.
            """
            return runtime.run(
                TOOL_NAME,
                SpendingArgs(start_date, end_date, flow, top_n),
                spending_handler,
                ToolResult[SpendingByCategoryData],
            )
