from datetime import date
from decimal import Decimal
from typing import Any

from financas_sync.bills import card_closing_month, card_due_date
from financas_sync.cashflow import CashFlow, cash_flow, pay_date
from financas_sync.categorize import Categorizer
from financas_sync.forecast import CONFIRMED, EXPECTED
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


def test_should_find_the_closing_month_of_the_bill_a_purchase_falls_in() -> None:
    assert card_closing_month(NUBANK_GOLD, date(2026, 12, 15)) == "2026-12"
    assert card_closing_month(NUBANK_GOLD, date(2026, 12, 16)) == "2027-01"
    assert card_closing_month(INTER_GOLD, date(2026, 12, 24)) == "2026-12"
    assert card_closing_month(INTER_GOLD, date(2026, 12, 26)) == "2027-01"


def test_should_walk_the_balance_day_by_day_paying_each_card_bill_in_one_line() -> None:
    result = flow(date(2026, 12, 10), date(2027, 1, 31))

    assert [(event.on, event.name, event.amount) for event in result.events[:6]] == [
        (date(2026, 12, 10), "Saldo em conta", Decimal("1000.00")),
        (date(2026, 12, 20), "Mesada", Decimal("550.00")),
        (date(2026, 12, 28), "Gasolina", Decimal("-150.00")),
        (date(2026, 12, 28), "Bolsa", Decimal("1300.00")),
        (date(2027, 1, 1), "Inter Gold (fatura dez/2026)", Decimal("-326.90")),
        (date(2027, 1, 20), "Mesada", Decimal("550.00")),
    ]
    assert ("Nubank Gold (fatura jan/2027)", date(2027, 1, 22), Decimal("-233.80")) in [
        (event.name, event.on, event.amount) for event in result.events
    ]
    assert result.events[-1].balance == Decimal("3639.30")


def test_should_mark_bank_values_as_confirmed_and_plan_values_as_expected() -> None:
    result = flow(date(2026, 12, 10), date(2027, 1, 31))

    situations = {event.name: event.situation for event in result.events}
    assert situations["Saldo em conta"] == CONFIRMED
    assert situations["Mesada"] == EXPECTED
    assert situations["Inter Gold (fatura dez/2026)"] == f"{CONFIRMED} + {EXPECTED}"


def test_should_point_to_the_tightest_day() -> None:
    result = flow(date(2026, 12, 10), date(2027, 1, 31), {"planejado": [{"nome": "Viagem", "valor": 1200, "data": "2026-12-12"}]})

    assert result.lowest is not None
    assert (result.lowest.on, result.lowest.balance) == (date(2026, 12, 12), Decimal("-200.00"))


def test_should_pay_a_card_purchase_inside_the_bill_it_falls_in() -> None:
    planned = {"planejado": [{"nome": "Passagens", "valor": 360, "data": "2026-12-08", "cartao": "Nubank Gold"}]}

    result = flow(date(2026, 12, 1), date(2026, 12, 31), planned)

    bills = [event for event in result.events if event.bill is not None]
    assert [(event.name, event.on, event.amount, event.situation) for event in bills] == [
        ("Nubank Gold (fatura dez/2026)", date(2026, 12, 22), Decimal("-360.00"), EXPECTED),
    ]
    assert [charge.name for charge in bills[0].bill.expected] == ["Passagens"]
    assert "Passagens" not in [event.name for event in result.events]


def test_should_keep_an_open_item_of_last_month_in_the_flow_as_due_today() -> None:
    planned = {"planejado": [{"nome": "Resto da gasolina", "valor": 50, "data": "2026-11-30"}]}

    result = flow(date(2026, 12, 1), date(2026, 12, 31), planned)

    assert (date(2026, 12, 1), "Resto da gasolina", Decimal("-50.00")) in [
        (event.on, event.name, event.amount) for event in result.events
    ]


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
