import tomllib
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from financas_sync.config import ConfigError
from financas_sync.domain import money
from financas_sync.validation import validate_planning

INCOME = "entrada"
OUTFLOW = "saida"


@dataclass(frozen=True)
class Recurring:
    name: str
    amount: Decimal
    direction: str
    day: int | None = None
    pattern: str | None = None
    start: str | None = None
    end: str | None = None
    card: str | None = None
    tolerance: Decimal = Decimal("0")

    def active_in(self, month: str) -> bool:
        return (self.start is None or self.start <= month) and (self.end is None or month <= self.end)


@dataclass(frozen=True)
class Planned:
    name: str
    amount: Decimal
    on: date
    pattern: str | None = None
    card: str | None = None


@dataclass(frozen=True)
class MonthlyValue:
    start: str
    amount: Decimal
    day: int | None = None


@dataclass(frozen=True)
class LimitGroup:
    name: str
    amount: Decimal
    categories: tuple[str, ...]


@dataclass(frozen=True)
class Budget:
    start: str
    limits: tuple[LimitGroup, ...]


@dataclass(frozen=True)
class CardConfig:
    number: str
    nickname: str
    due_day: int
    closing_day: int
    legacy: bool = False


@dataclass(frozen=True)
class Planning:
    incomes: tuple[Recurring, ...] = ()
    outflows: tuple[Recurring, ...] = ()
    subscriptions: tuple[Recurring, ...] = ()
    reserves: tuple[MonthlyValue, ...] = ()
    budgets: tuple[Budget, ...] = ()
    planned: tuple[Planned, ...] = ()
    cards: tuple[CardConfig, ...] = ()
    nicknames: tuple[tuple[str, str], ...] = ()

    def reserve_for(self, month: str) -> Decimal:
        entry = self.reserve_entry(month)
        return entry.amount if entry else Decimal("0.00")

    def budget_for(self, month: str) -> Budget | None:
        applicable = [budget for budget in self.budgets if budget.start <= month]
        return max(applicable, key=lambda budget: budget.start) if applicable else None

    def item_name(self, name: str) -> str | None:
        items = [*self.incomes, *self.outflows, *self.subscriptions, *self.planned]
        return next((item.name for item in items if item.name.lower() == name.lower()), None)

    def card(self, number: str) -> CardConfig | None:
        return next((card for card in self.cards if card.number == number), None)

    def card_named(self, nickname: str) -> CardConfig | None:
        return next((card for card in self.cards if card.nickname.lower() == nickname.lower()), None)

    def reserve_entry(self, month: str) -> MonthlyValue | None:
        applicable = [reserve for reserve in self.reserves if reserve.start <= month]
        return max(applicable, key=lambda reserve: reserve.start) if applicable else None

    def nickname(self, name: str, number: str) -> str:
        card = self.card(number)
        if card:
            return card.nickname
        for fragment, nickname in self.nicknames:
            if fragment.lower() in name.lower():
                return nickname
        return name


def load_planning(path: Path) -> Planning:
    try:
        with path.open("rb") as file:
            return parse_planning(tomllib.load(file))
    except (tomllib.TOMLDecodeError, ConfigError) as error:
        raise ConfigError(f"{path.name}:\n{error}") from error


def parse_planning(data: dict[str, Any]) -> Planning:
    validate_planning(data)
    return Planning(
        incomes=tuple(parse_recurring(entry, INCOME) for entry in data.get("entrada", [])),
        outflows=tuple(parse_recurring(entry, OUTFLOW) for entry in data.get("saida", [])),
        subscriptions=tuple(parse_recurring(entry, OUTFLOW) for entry in data.get("assinatura", [])),
        reserves=tuple(MonthlyValue(entry["de"], money(entry["valor"]), entry.get("dia")) for entry in data.get("reserva", [])),
        budgets=tuple(parse_budget(entry) for entry in data.get("orcamento", [])),
        planned=tuple(
            Planned(entry["nome"], money(entry["valor"]), parse_date(entry["data"]), entry.get("padrao"), entry.get("cartao"))
            for entry in data.get("planejado", [])
        ),
        cards=tuple(
            CardConfig(
                str(entry["numero"]),
                entry["apelido"],
                entry["vencimento"],
                entry["fechamento"],
                entry.get("legado", False),
            )
            for entry in data.get("cartao", [])
        ),
        nicknames=tuple(data.get("apelidos", {}).items()),
    )


def parse_recurring(entry: dict[str, Any], direction: str) -> Recurring:
    return Recurring(
        name=entry["nome"],
        amount=money(entry["valor"]),
        direction=direction,
        day=entry.get("dia"),
        pattern=entry.get("padrao"),
        start=entry.get("de"),
        end=entry.get("ate"),
        card=str(entry["cartao"]) if "cartao" in entry else None,
        tolerance=Decimal(str(entry.get("tolerancia", 0))),
    )


def parse_budget(entry: dict[str, Any]) -> Budget:
    return Budget(
        start=entry["de"],
        limits=tuple(
            LimitGroup(limit["nome"], money(limit["valor"]), tuple(limit.get("categorias", [limit["nome"]])))
            for limit in entry["limites"]
        ),
    )


def parse_date(value: str | date) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value)
