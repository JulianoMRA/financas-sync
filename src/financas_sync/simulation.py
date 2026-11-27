from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import ROUND_DOWN, Decimal

from financas_sync.bills import card_due_date
from financas_sync.painel import PainelBuilder, add_months, clamped_date
from financas_sync.planning import INCOME, OUTFLOW, CardConfig, Planned, Planning, Recurring
from financas_sync.projection import ProjectedMonth, Projection, project

CENT = Decimal("0.01")


class SimulationError(ValueError):
    pass


@dataclass(frozen=True)
class Scenario:
    """A what-if: a purchase (one-off or in installments), a monthly cost or an income. Nothing is saved."""

    name: str
    amount: Decimal
    on: date
    installments: int = 1
    card: str | None = None
    monthly: bool = False
    until: str | None = None
    income: bool = False


@dataclass(frozen=True)
class ComparedMonth:
    label: str
    before: ProjectedMonth
    after: ProjectedMonth


@dataclass(frozen=True)
class Simulation:
    scenario: Scenario
    before: Projection
    after: Projection
    rows: tuple[ComparedMonth, ...] = field(default_factory=tuple)


def split_installments(amount: Decimal, count: int) -> list[Decimal]:
    share = (amount / count).quantize(CENT, rounding=ROUND_DOWN)
    return [share] * (count - 1) + [amount - share * (count - 1)]


def installment_card(planning: Planning, name: str | None) -> CardConfig:
    if name:
        card = planning.card_named(name)
        if card is None:
            raise SimulationError(f"Cartão {name!r} não está no planejamento.toml.")
        return card
    card = next((card for card in planning.cards if not card.legacy), None)
    if card is None:
        raise SimulationError("Nenhum cartão em uso no planejamento.toml pra parcelar.")
    return card


def installment_items(planning: Planning, scenario: Scenario) -> tuple[Planned, ...]:
    card = installment_card(planning, scenario.card)
    first_due = card_due_date(card, scenario.on)
    items: list[Planned] = []
    for index, share in enumerate(split_installments(scenario.amount, scenario.installments)):
        year, month = add_months(first_due.year, first_due.month, index)
        name = f"{scenario.name} ({index + 1}/{scenario.installments})"
        items.append(Planned(name, share, clamped_date(year, month, card.due_day)))
    return tuple(items)


def apply_scenario(planning: Planning, scenario: Scenario, today: date) -> Planning:
    if scenario.on < today:
        raise SimulationError(f"A data {scenario.on.isoformat()} já passou: simule a partir de hoje.")
    if scenario.amount <= 0 or scenario.installments < 1:
        raise SimulationError("Valor e número de parcelas precisam ser positivos.")
    month = scenario.on.strftime("%Y-%m")
    if scenario.monthly or scenario.income:
        item = Recurring(
            name=scenario.name,
            amount=scenario.amount,
            direction=INCOME if scenario.income else OUTFLOW,
            day=scenario.on.day,
            start=month,
            end=scenario.until if scenario.monthly else month,
            card=scenario.card,
        )
        if scenario.income:
            return replace(planning, incomes=(*planning.incomes, item))
        return replace(planning, outflows=(*planning.outflows, item))
    if scenario.installments > 1:
        return replace(planning, planned=(*planning.planned, *installment_items(planning, scenario)))
    purchase = Planned(scenario.name, scenario.amount, scenario.on, card=scenario.card)
    return replace(planning, planned=(*planning.planned, purchase))


def simulate(
    builder_for: Callable[[Planning], PainelBuilder], planning: Planning, scenario: Scenario, months: int
) -> Simulation:
    current = builder_for(planning)
    before = project(current, months)
    after = project(builder_for(apply_scenario(planning, scenario, current.today)), months)
    rows = tuple(ComparedMonth(old.label, old, new) for old, new in zip(before.rows, after.rows, strict=True))
    return Simulation(scenario, before, after, rows)
