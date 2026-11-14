"""The get_monthly_trend tool: month by month totals or category series."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import Field

from my_finance_mcp.data.rows import CategoryRow, TransactionRow
from my_finance_mcp.domain.categories import normalize_name, resolve_categories
from my_finance_mcp.domain.category_types import (
    UNCATEGORIZED_LABEL,
    display_name,
)
from my_finance_mcp.domain.money import to_output
from my_finance_mcp.domain.periods import month_bounds, month_window
from my_finance_mcp.server.runtime import CallContext, ToolOutput, ToolRuntime
from my_finance_mcp.server.schemas.envelope import (
    Period,
    ToolResult,
    WarningCode,
    ordered_warnings,
)
from my_finance_mcp.server.schemas.trend import (
    CategoriesTrend,
    CategoryPoint,
    CategoryTrendSeries,
    MonthlyTrendData,
    MonthValue,
    TotalsPoint,
    TotalsStats,
    TotalsTrend,
    TrendStats,
)
from my_finance_mcp.server.tools._types import TrendCategories, YearMonth
from my_finance_mcp.services.trend import (
    Month,
    SeriesStats,
    SeriesTarget,
    category_series,
    monthly_totals,
    series_stats,
)

TOOL_NAME = "get_monthly_trend"

Months = Annotated[
    int, Field(ge=1, le=36, description="Quantidade de meses na série.")
]
EndMonth = Annotated[
    YearMonth | None,
    Field(description="Último mês da série. Padrão: mês atual."),
]


@dataclass(frozen=True)
class TrendArgs:
    months: int
    end_month: str | None
    categories: list[str] | None


def month_label(month: Month) -> str:
    year, number = month
    return f"{year:04d}-{number:02d}"


def stats_output(stats: SeriesStats | None) -> TrendStats | None:
    if stats is None:
        return None
    return TrendStats(
        avg=to_output(stats.avg),
        median=to_output(stats.median),
        min=MonthValue(
            month=month_label(stats.min[0]), value=to_output(stats.min[1])
        ),
        max=MonthValue(
            month=month_label(stats.max[0]), value=to_output(stats.max[1])
        ),
    )


def series_targets(
    names: Sequence[str], categories: Sequence[CategoryRow]
) -> list[SeriesTarget]:
    """Targets of the names, in the order received.

    Each name is resolved alone so the series keep the order of the names.
    A name that matches categories differing only by accents gives one
    series for each of them, and a category named twice gives one series.
    """
    targets: list[SeriesTarget] = []
    seen: set[int | None] = set()
    for name in names:
        selection = resolve_categories([name], categories)
        matches = sorted(
            (
                SeriesTarget(key=c.id, name=display_name(c.name), flow=c.flow)
                for c in categories
                if c.id in selection.category_ids
            ),
            key=lambda t: (normalize_name(t.name), t.name, t.key),
        )
        if selection.include_uncategorized:
            matches.append(
                SeriesTarget(key=None, name=UNCATEGORIZED_LABEL, flow="saida")
            )
        for target in matches:
            if target.key not in seen:
                seen.add(target.key)
                targets.append(target)
    return targets


def counts_in_window(
    row: TransactionRow,
    window: set[Month],
    targets: Sequence[SeriesTarget] | None,
) -> bool:
    """Whether the row is data of the trend asked for."""
    if row.flow is None or (row.date.year, row.date.month) not in window:
        return False
    if targets is None:
        return True
    return any(row.category_id == t.key and row.flow == t.flow for t in targets)


def trend_handler(
    ctx: CallContext, args: TrendArgs
) -> ToolOutput[MonthlyTrendData]:
    today = ctx.today
    current = (today.year, today.month)
    if args.end_month is None:
        end = current
    else:
        year, number = args.end_month.split("-")
        end = (int(year), int(number))
    window = month_window(args.months, *end)
    targets = (
        series_targets(args.categories, ctx.data.categories())
        if args.categories
        else None
    )
    first_day = month_bounds(*window[0])[0]
    last_day = month_bounds(*end)[1]
    # The year-to-date balance needs the months since January of the first
    # year, even those before the window.
    loaded = ctx.data.transactions_between(date(window[0][0], 1, 1), last_day)

    months = set(window)
    has_data = any(counts_in_window(r, months, targets) for r in loaded.rows)
    if targets is None:
        data = totals_trend(loaded.rows, window, today, has_data)
    else:
        data = categories_trend(loaded.rows, window, targets, current, has_data)

    # Warnings come from the months: a window that ends in the month of today
    # runs past today, but none of its months is in the future.
    warnings: list[WarningCode] = []
    if not has_data:
        warnings.append("NO_DATA")
    if current in months:
        warnings.append("PARTIAL_PERIOD")
    if end > current:
        warnings.append("INCLUDES_FUTURE")
    return ToolOutput(
        data=data,
        warnings=ordered_warnings([*warnings, *loaded.warnings]),
        period=Period(start_date=first_day, end_date=last_day),
    )


def totals_trend(
    rows: Sequence[TransactionRow],
    window: Sequence[Month],
    today: date,
    has_data: bool,
) -> TotalsTrend:
    series = monthly_totals(rows, window, today)
    stats = series_stats(
        [(p.month, p.saidas, not (p.partial or p.future)) for p in series]
    )
    saidas = stats_output(stats) if has_data else None
    return TotalsTrend(
        mode="totals",
        series=[
            TotalsPoint(
                month=month_label(p.month),
                entradas=to_output(p.entradas),
                saidas=to_output(p.saidas),
                investimentos=to_output(p.investimentos),
                saldo=to_output(p.saldo),
                saldo_acumulado_ano=to_output(p.saldo_acumulado_ano),
                partial=p.partial,
            )
            for p in series
        ],
        stats=None if saidas is None else TotalsStats(saidas=saidas),
    )


def categories_trend(
    rows: Sequence[TransactionRow],
    window: Sequence[Month],
    targets: Sequence[SeriesTarget],
    current: Month,
    has_data: bool,
) -> CategoriesTrend:
    def stats(points: Sequence[tuple[Month, Decimal]]) -> TrendStats | None:
        if not has_data:
            return None
        return stats_output(
            series_stats([(m, value, m < current) for m, value in points])
        )

    return CategoriesTrend(
        mode="categories",
        series=[
            CategoryTrendSeries(
                category=s.name,
                flow=s.flow,
                points=[
                    CategoryPoint(
                        month=month_label(m),
                        total=to_output(value),
                        partial=m == current,
                    )
                    for m, value in s.points
                ],
                stats=stats(s.points),
            )
            for s in category_series(rows, window, targets)
        ],
    )


class TrendTools:
    def register(self, finance_tool, runtime: ToolRuntime) -> None:
        @finance_tool
        def get_monthly_trend(
            months: Months = 12,
            end_month: EndMonth = None,
            categories: TrendCategories = None,
        ) -> ToolResult[MonthlyTrendData]:
            """Série mensal de entradas, saídas, investimentos e saldo, ou de
            categorias específicas. Use para tendências ("meus gastos estão
            subindo?", "como evoluiu Mercado no ano?"). Sem categories,
            devolve os totais de cada mês. Com categories, devolve a série de
            cada categoria. O mês corrente vem marcado como parcial e fica
            fora das estatísticas.
            """
            return runtime.run(
                TOOL_NAME,
                TrendArgs(months, end_month, categories),
                trend_handler,
                ToolResult[MonthlyTrendData],
            )
