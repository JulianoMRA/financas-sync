from dataclasses import dataclass, field
from decimal import Decimal

from financas_sync.painel import ZERO, MonthFlow, PainelBuilder, month_cycle, next_month_cycle


@dataclass(frozen=True)
class ProjectedMonth(MonthFlow):
    carry: Decimal = ZERO


@dataclass(frozen=True)
class Projection:
    current: str
    start: Decimal
    rows: tuple[ProjectedMonth, ...] = field(default_factory=tuple)

    @property
    def lowest(self) -> ProjectedMonth | None:
        return min(self.rows, key=lambda row: row.carry) if self.rows else None


def project(builder: PainelBuilder, months: int) -> Projection:
    """Month by month from the end of the current month: carry = what is left after every month's limits are spent."""
    painel = builder.build()
    # The current month's remaining limits are assumed spent, so the carry never counts on unspent budget.
    start = painel.cash_free - max(painel.limits_free or ZERO, ZERO)
    statuses = list(painel.cards)
    rows: list[ProjectedMonth] = []
    carry = start
    cycle = month_cycle(painel.today)
    for _ in range(months):
        upcoming = next_month_cycle(cycle)
        flow = builder.month_flow(upcoming, previous_end=cycle.end, statuses=statuses)
        carry += flow.slack
        rows.append(ProjectedMonth(**vars(flow), carry=carry))
        cycle = upcoming
    return Projection(painel.cycle.label, start, tuple(rows))
