from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from financas_sync.bills import card_due_date
from financas_sync.forecast import CONFIRMED, EXPECTED, BillForecast, bill_forecasts, card_of
from financas_sync.painel import ZERO, AgendaItem, PainelBuilder, clamped_date, cycles_until
from financas_sync.planning import Planning

OPENING = "Saldo em conta"
RESERVE = "Reserva (caixinha)"


@dataclass(frozen=True)
class FlowEvent:
    on: date
    name: str
    amount: Decimal
    balance: Decimal = ZERO
    situation: str = EXPECTED
    bill: BillForecast | None = None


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
    """Plan items paid straight from the account; charges on a card are paid inside their bill."""
    events: list[FlowEvent] = []
    for cycle in cycles_until(builder.today, until):
        for item in builder.pending_agenda(cycle):
            # Overdue income is not counted: money that did not arrive cannot be spent.
            if (item.late and item.amount > 0) or card_of(builder.planning, item):
                continue
            events.append(FlowEvent(item.on, item.name, item.amount))
        reserve = builder.planning.reserve_entry(cycle.label)
        if reserve:
            pending = max(reserve.amount - builder.reserve_applied(cycle), ZERO)
            if pending > ZERO:
                on = clamped_date(cycle.start.year, cycle.start.month, reserve.day or 31)
                events.append(FlowEvent(on, RESERVE, -pending))
    return events


def bill_events(builder: PainelBuilder, until: date) -> list[FlowEvent]:
    return [
        FlowEvent(forecast.due_date, forecast.label, -forecast.total, situation=forecast.situation, bill=forecast)
        for forecast in bill_forecasts(builder, until)
    ]


def cash_flow(builder: PainelBuilder, until: date) -> CashFlow:
    """The account balance day by day, without the day-to-day spending covered by the category limits."""
    today = builder.today
    pending = [
        replace(event, on=max(event.on, today))
        for event in [*scheduled_events(builder, until), *bill_events(builder, until)]
        if event.on <= until
    ]
    # Outflows go before income on the same day, so the tightest point is never understated.
    pending.sort(key=lambda event: (event.on, event.amount > 0, event.amount))
    balance = builder.cash_balance()
    events = [FlowEvent(today, OPENING, balance, balance, situation=CONFIRMED)]
    for event in pending:
        balance += event.amount
        events.append(replace(event, balance=balance))
    return CashFlow(today, until, tuple(events))
