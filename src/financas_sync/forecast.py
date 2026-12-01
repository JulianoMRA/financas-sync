from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from financas_sync.bills import card_closing_month, card_due_date
from financas_sync.domain import month_label
from financas_sync.painel import ZERO, AgendaItem, PainelBuilder, cycles_until
from financas_sync.planning import CardConfig, Planning

CONFIRMED = "confirmado"
EXPECTED = "esperado"


@dataclass(frozen=True)
class ExpectedCharge:
    on: date
    name: str
    amount: Decimal


@dataclass(frozen=True)
class BillForecast:
    """A card bill: what the bank already posted (confirmed) and what the plan still expects to fall in it."""

    card: str
    month: str
    due_date: date
    confirmed: Decimal = ZERO
    expected: tuple[ExpectedCharge, ...] = field(default_factory=tuple)

    @property
    def label(self) -> str:
        return f"{self.card} (fatura {month_label(self.month)})"

    @property
    def expected_total(self) -> Decimal:
        return sum((charge.amount for charge in self.expected), ZERO)

    @property
    def total(self) -> Decimal:
        return self.confirmed + self.expected_total

    @property
    def situation(self) -> str:
        if not self.expected:
            return CONFIRMED
        return EXPECTED if self.confirmed == ZERO else f"{CONFIRMED} + {EXPECTED}"


def card_of(planning: Planning, item: AgendaItem) -> CardConfig | None:
    """The card an outgoing plan item is charged on, when it is one the plan knows."""
    if item.amount >= 0 or not item.card:
        return None
    return planning.card_named(item.card)


def bill_forecasts(builder: PainelBuilder, until: date) -> list[BillForecast]:
    """Every card bill due up to `until`, with the plan items still expected in each."""
    forecasts: dict[tuple[str, date], BillForecast] = {}
    for status in builder.card_statuses():
        for bill in status.payable():
            if bill.due_date <= until:
                forecasts[(status.nickname, bill.due_date)] = BillForecast(status.nickname, bill.month, bill.due_date, bill.amount)
    for cycle in cycles_until(builder.today, until):
        for item in builder.open_agenda(cycle):
            card = card_of(builder.planning, item)
            if card is None:
                continue
            # A charge that has not posted yet can only fall in a bill still open today.
            charge_on = max(item.on, builder.today)
            due = card_due_date(card, charge_on)
            if due > until:
                continue
            key = (card.nickname, due)
            current = forecasts.get(key) or BillForecast(card.nickname, card_closing_month(card, charge_on), due)
            charge = ExpectedCharge(item.on, item.name, -item.amount)
            forecasts[key] = replace(current, expected=(*current.expected, charge))
    return sorted(forecasts.values(), key=lambda forecast: (forecast.due_date, forecast.card))
