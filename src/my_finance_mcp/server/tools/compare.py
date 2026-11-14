"""The compare_periods tool: what changed by category between two periods."""

from dataclasses import dataclass
from datetime import date
from typing import Annotated

from pydantic import Field

from my_finance_mcp.domain.category_types import Flow
from my_finance_mcp.domain.money import pct, to_output
from my_finance_mcp.domain.periods import (
    period_warnings,
    periods_overlap,
    validate_period,
)
from my_finance_mcp.server.runtime import CallContext, ToolOutput, ToolRuntime
from my_finance_mcp.server.schemas.compare import (
    CategoryComparison,
    CompareOthers,
    ComparePeriodsData,
    PeriodTotals,
)
from my_finance_mcp.server.schemas.envelope import (
    ToolResult,
    WarningCode,
    ordered_warnings,
)
from my_finance_mcp.services import compare as compare_service
from my_finance_mcp.services.compare import PeriodSide

TOOL_NAME = "compare_periods"

BaseStartDate = Annotated[
    date,
    Field(
        description=(
            "Início do período base (a referência, geralmente o mais antigo)."
        )
    ),
]
BaseEndDate = Annotated[
    date, Field(description="Fim do período base, inclusivo.")
]
TargetStartDate = Annotated[
    date, Field(description="Início do período comparado.")
]
TargetEndDate = Annotated[
    date, Field(description="Fim do período comparado, inclusivo.")
]
CompareFlow = Annotated[Flow, Field(description="Fluxo comparado.")]
CompareTopN = Annotated[
    int,
    Field(
        ge=1,
        le=30,
        description="Quantas categorias detalhar, pela maior variação absoluta.",
    ),
]


@dataclass(frozen=True)
class CompareArgs:
    base_start_date: date
    base_end_date: date
    target_start_date: date
    target_end_date: date
    flow: Flow
    top_n: int


def _totals(side: PeriodSide) -> PeriodTotals:
    return PeriodTotals(
        start_date=side.start,
        end_date=side.end,
        total=to_output(side.total),
        days=side.days,
        daily_avg=to_output(side.daily_avg),
    )


def compare_handler(
    ctx: CallContext, args: CompareArgs
) -> ToolOutput[ComparePeriodsData]:
    base = (args.base_start_date, args.base_end_date)
    target = (args.target_start_date, args.target_end_date)
    # The base is checked first, so a call with both periods wrong gets the
    # base error and fixes one period at a time.
    validate_period(*base, "base_")
    validate_period(*target, "target_")
    base_loaded = ctx.data.transactions_between(*base)
    target_loaded = ctx.data.transactions_between(*target)
    comparison = compare_service.compare_periods(
        base_loaded.rows,
        target_loaded.rows,
        base,
        target,
        args.flow,
        args.top_n,
        ctx.today,
    )
    # Percentages use the unrounded values, so rounding is applied once.
    base_avg = comparison.base.daily_avg
    data = ComparePeriodsData(
        flow=args.flow,
        base=_totals(comparison.base),
        target=_totals(comparison.target),
        delta=to_output(comparison.delta),
        delta_pct=pct(comparison.delta, comparison.base.total),
        daily_avg_delta_pct=pct(
            comparison.target.daily_avg - base_avg, base_avg
        ),
        categories=[
            CategoryComparison(
                category=entry.name,
                base=to_output(entry.base),
                target=to_output(entry.target),
                delta=to_output(entry.delta),
                delta_pct=pct(entry.delta, entry.base),
                status=entry.status,
            )
            for entry in comparison.categories
        ],
        others=(
            CompareOthers(
                category_count=comparison.others.category_count,
                delta=to_output(comparison.others.delta),
            )
            if comparison.others
            else None
        ),
    )
    no_data: tuple[WarningCode, ...] = (
        () if comparison.has_data else ("NO_DATA",)
    )
    overlap: tuple[WarningCode, ...] = (
        ("OVERLAPPING_PERIODS",) if periods_overlap(*base, *target) else ()
    )
    warnings = ordered_warnings(
        [
            *no_data,
            *period_warnings(*base, ctx.today),
            *period_warnings(*target, ctx.today),
            *base_loaded.warnings,
            *target_loaded.warnings,
            *overlap,
        ]
    )
    # Two periods have no single period to report, so meta.period is left out.
    return ToolOutput(data=data, warnings=warnings)


class CompareTools:
    def register(self, finance_tool, runtime: ToolRuntime) -> None:
        @finance_tool
        def compare_periods(
            base_start_date: BaseStartDate,
            base_end_date: BaseEndDate,
            target_start_date: TargetStartDate,
            target_end_date: TargetEndDate,
            flow: CompareFlow = "saida",
            top_n: CompareTopN = 10,
        ) -> ToolResult[ComparePeriodsData]:
            """Compara dois períodos e mostra o que mudou por categoria. O
            período "base" é a referência e o "target" é o comparado. Delta =
            target − base. Use para "gastei mais que mês passado?", "o que
            mudou entre o 1º e o 2º semestre?". Se algum dos períodos for
            parcial (inclui o mês corrente), compare pela média diária
            (daily_avg_delta_pct), não pelo total.
            """
            return runtime.run(
                TOOL_NAME,
                CompareArgs(
                    base_start_date,
                    base_end_date,
                    target_start_date,
                    target_end_date,
                    flow,
                    top_n,
                ),
                compare_handler,
                ToolResult[ComparePeriodsData],
            )
