from datetime import date
from decimal import Decimal
from typing import Any

from financas_sync.bills import card_due_date
from financas_sync.cashflow import CashFlow, cash_flow, pay_date
from financas_sync.categorize import Categorizer
from financas_sync.painel import PainelBuilder, month_cycle
from financas_sync.planning import CardConfig, parse_planning
from financas_sync.projection import project
from tests.test_painel import (
    BASE_PLANNING,
    BASE_TRANSACTIONS,
    CATEGORIES,
    INTER_CARD,
    INTER_CLOSED,
    NUBANK,
    NUBANK_CARD,
)

NUBANK_GOLD = CardConfig("1111", "Nubank Gold", due_day=22, closing_day=15)
INTER_GOLD = CardConfig("2222", "Inter Gold", due_day=1, closing_day=24, legacy=True)


def flow(today: date, until: date, overrides: dict[str, Any] | None = None) -> CashFlow:
    builder = PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        BASE_TRANSACTIONS,
        [INTER_CLOSED],
        parse_planning({**BASE_PLANNING, **(overrides or {})}),
        Categorizer(CATEGORIES, []),
        today,
    )
    return cash_flow(builder, until)


def test_should_find_the_due_date_of_the_bill_a_purchase_falls_in() -> None:
    assert card_due_date(NUBANK_GOLD, date(2026, 12, 15)) == date(2026, 12, 22)
    assert card_due_date(NUBANK_GOLD, date(2026, 12, 16)) == date(2027, 1, 22)
    assert card_due_date(INTER_GOLD, date(2026, 12, 24)) == date(2027, 1, 1)
    assert card_due_date(INTER_GOLD, date(2026, 12, 26)) == date(2027, 2, 1)


def test_should_walk_the_balance_day_by_day_paying_cards_on_the_due_date() -> None:
    result = flow(date(2026, 12, 10), date(2027, 1, 31))

    assert [(event.on, event.name, event.amount) for event in result.events[:6]] == [
        (date(2026, 12, 10), "Saldo em conta", Decimal("1000.00")),
        (date(2026, 12, 20), "Mesada", Decimal("550.00")),
        (date(2026, 12, 28), "Gasolina", Decimal("-150.00")),
        (date(2026, 12, 28), "Bolsa", Decimal("1300.00")),
        (date(2027, 1, 1), "Inter Gold (fatura dez/2026)", Decimal("-300.00")),
        (date(2027, 1, 1), "YouTube", Decimal("-26.90")),
    ]
    assert ("Nubank Gold (fatura jan/2027)", date(2027, 1, 22), Decimal("-166.90")) in [
        (event.name, event.on, event.amount) for event in result.events
    ]
    assert result.events[-1].balance == Decimal("3639.30")


def test_should_point_to_the_tightest_day() -> None:
    result = flow(date(2026, 12, 10), date(2027, 1, 31), {"planejado": [{"nome": "Viagem", "valor": 1200, "data": "2026-12-12"}]})

    assert result.lowest is not None
    assert (result.lowest.on, result.lowest.balance) == (date(2026, 12, 12), Decimal("-200.00"))


def test_should_pay_a_card_purchase_on_the_due_date_of_its_bill() -> None:
    planned = {"planejado": [{"nome": "Passagens", "valor": 360, "data": "2026-12-08", "cartao": "Nubank Gold"}]}

    result = flow(date(2026, 12, 1), date(2026, 12, 31), planned)

    assert ("Passagens", date(2026, 12, 22)) in [(event.name, event.on) for event in result.events]


def test_should_place_the_reserve_on_its_day() -> None:
    result = flow(date(2026, 12, 10), date(2027, 1, 31), {"reserva": [{"de": "2027-01", "valor": 200, "dia": 10}]})

    assert ("Reserva (caixinha)", date(2027, 1, 10), Decimal("-200.00")) in [
        (event.name, event.on, event.amount) for event in result.events
    ]


def test_should_end_where_the_projection_ends_except_card_charges_paid_after_the_horizon() -> None:
    overrides = {
        "orcamento": [{"de": "2027-01", "limites": [{"nome": "Alimentação", "valor": 300}]}],
        "planejado": [{"nome": "Roupa", "valor": 300, "data": "2027-02-20", "cartao": "Nubank Gold"}],
    }
    builder = PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        BASE_TRANSACTIONS,
        [INTER_CLOSED],
        parse_planning({**BASE_PLANNING, **overrides}),
        Categorizer(CATEGORIES, []),
        date(2026, 12, 10),
    )
    until = date(2027, 3, 31)
    painel = builder.build()
    rows = project(builder, 3).rows
    last_month = builder.pending_agenda(month_cycle(until))
    paid_later = -sum((item.amount for item in last_month if item.card and pay_date(builder.planning, item) > until), Decimal("0"))

    budgets = sum((row.budget for row in rows), Decimal("0")) + max(painel.limits_free or Decimal("0"), Decimal("0"))
    end = cash_flow(builder, until).events[-1].balance

    assert paid_later > 0
    assert end - budgets - paid_later == rows[-1].carry
