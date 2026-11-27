from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from financas_sync.bills import card_due_date
from financas_sync.domain import month_label
from financas_sync.painel import ZERO, AgendaItem, PainelBuilder, clamped_date, month_cycle, next_month_cycle
from financas_sync.planning import Planning

OPENING = "Saldo em conta"
RESERVE = "Reserva (caixinha)"


@dataclass(frozen=True)
class FlowEvent:
    on: date
    name: str
    amount: Decimal
    balance: Decimal = ZERO


@dataclass(frozen=True)
class CashFlow:
    today: date
    until: date
    events: tuple[FlowEvent, ...] = field(default_factory=tuple)

    @property
    def lowest(self) -> FlowEvent | None:
        return min(self.events, key=lambda event: event.balance) if self.events else None


def pay_date(planning: Planning, item: AgendaItem) -> date:
    """A charge on a card leaves the account on the due date of the bill it falls in."""
    card = planning.card_named(item.card) if item.card else None
    return card_due_date(card, item.on) if card else item.on


def scheduled_events(builder: PainelBuilder, until: date) -> list[FlowEvent]:
    planning = builder.planning
    events: list[FlowEvent] = []
    cycle = month_cycle(builder.today)
    while cycle.start <= until:
        for item in builder.pending_agenda(cycle):
            # Overdue income is not counted: money that did not arrive cannot be spent.
            if not (item.late and item.amount > 0):
                events.append(FlowEvent(pay_date(planning, item), item.name, item.amount))
        reserve = planning.reserve_entry(cycle.label)
        if reserve:
            pending = max(reserve.amount - builder.reserve_applied(cycle), ZERO)
            if pending > ZERO:
                on = clamped_date(cycle.start.year, cycle.start.month, reserve.day or 31)
                events.append(FlowEvent(on, RESERVE, -pending))
        cycle = next_month_cycle(cycle)
    return events


def bill_events(builder: PainelBuilder) -> list[FlowEvent]:
    return [
        FlowEvent(bill.due_date, f"{status.nickname} (fatura {month_label(bill.month)})", -bill.amount)
        for status in builder.card_statuses()
        for bill in status.payable()
    ]


def cash_flow(builder: PainelBuilder, until: date) -> CashFlow:
    """The account balance day by day, without the day-to-day spending covered by the category limits."""
    today = builder.today
    pending = [
        FlowEvent(max(event.on, today), event.name, event.amount)
        for event in [*scheduled_events(builder, until), *bill_events(builder)]
        if event.on <= until
    ]
    # Outflows go before income on the same day, so the tightest point is never understated.
    pending.sort(key=lambda event: (event.on, event.amount > 0, event.amount))
    balance = builder.cash_balance()
    events = [FlowEvent(today, OPENING, balance, balance)]
    for event in pending:
        balance += event.amount
        events.append(FlowEvent(event.on, event.name, event.amount, balance))
    return CashFlow(today, until, tuple(events))
