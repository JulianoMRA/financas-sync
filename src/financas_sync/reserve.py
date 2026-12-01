from dataclasses import dataclass
from decimal import Decimal

from financas_sync.domain import Investment
from financas_sync.planning import Planning

ZERO = Decimal("0.00")


@dataclass(frozen=True)
class ReserveStatus:
    """The emergency reserve: every invested balance counts, compared with what the plan asked for so far."""

    balance: Decimal
    planned_to_date: Decimal
    applied_this_month: Decimal
    planned_this_month: Decimal

    @property
    def gap(self) -> Decimal:
        return max(self.planned_to_date - self.balance, ZERO)


def months_between(first: str, last: str) -> list[str]:
    year, month = (int(part) for part in first.split("-"))
    months: list[str] = []
    while f"{year:04d}-{month:02d}" <= last:
        months.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def reserve_status(investments: list[Investment], planning: Planning, applied_this_month: Decimal, month: str) -> ReserveStatus:
    balance = sum((investment.balance for investment in investments if investment.balance > ZERO), ZERO)
    first = min((reserve.start for reserve in planning.reserves), default=None)
    planned = sum((planning.reserve_for(each) for each in months_between(first, month)), ZERO) if first else ZERO
    return ReserveStatus(balance, planned, applied_this_month, planning.reserve_for(month))
