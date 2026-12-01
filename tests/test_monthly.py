from datetime import date, datetime
from decimal import Decimal

from financas_sync.categorize import Categorizer
from financas_sync.confirmations import DONE, Confirmation
from financas_sync.domain import Bill
from financas_sync.monthly import MonthReport, month_markdown, month_report
from financas_sync.painel import PainelBuilder
from financas_sync.planning import parse_planning
from tests.test_painel import (
    BASE_PLANNING,
    BASE_TRANSACTIONS,
    CATEGORIES,
    INTER_CARD,
    INTER_CLOSED,
    NUBANK,
    NUBANK_CARD,
    tx,
)

DECEMBER = [
    *BASE_TRANSACTIONS,
    tx("mesada", NUBANK, date(2026, 12, 20), "550.00", "Transferência Recebida|JOSE SILVA COSTA"),
    tx("presente", NUBANK, date(2026, 12, 24), "200.00", "Transferência Recebida", counterpart="TIA ANA"),
    tx("interno", NUBANK, date(2026, 12, 26), "300.00", "Transferência Recebida", pluggy_category="Same person transfer"),
]
INTER_DECEMBER_BILL = Bill("b2", "inter-card", date(2026, 12, 1), date(2026, 11, 24), Decimal("2449.64"), Decimal("2449.64"))


def report(as_of: date, confirmations: list[Confirmation] | None = None) -> MonthReport:
    categories = CATEGORIES.__class__(CATEGORIES.variable, CATEGORIES.rules, (*CATEGORIES.pluggy, ("Same person transfer", "Ignorar")))
    builder = PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        DECEMBER,
        [INTER_CLOSED, INTER_DECEMBER_BILL],
        parse_planning(BASE_PLANNING),
        Categorizer(categories, [], DECEMBER),
        as_of,
        confirmations or [],
    )
    return month_report(builder, "2026-12")


def test_should_tell_the_state_of_each_fixed_item() -> None:
    states = {line.name: line.state for line in report(date(2026, 12, 31)).fixed}

    assert states == {
        "Bolsa": "pendente",
        "Mesada": "pago",
        "Gasolina": "pela data",
        "iCloud": "pago",
        "YouTube": "pendente",
    }


def test_should_show_confirmed_items_as_confirmed() -> None:
    states = {line.name: line.state for line in report(date(2026, 12, 31), [Confirmation("Bolsa", "2026-12", DONE)]).fixed}

    assert states["Bolsa"] == "confirmado"


def test_should_list_money_that_came_in_without_own_transfers() -> None:
    incomes = [(line.on, line.amount) for line in report(date(2026, 12, 31)).incomes]

    assert incomes == [(date(2026, 12, 20), Decimal("550.00")), (date(2026, 12, 24), Decimal("200.00"))]


def test_should_list_bills_due_in_the_month() -> None:
    bills = [(line.card, line.due, line.amount, line.state) for line in report(date(2026, 12, 31)).bills]

    assert ("Inter Gold", date(2026, 12, 1), Decimal("2449.64"), "paga") in bills


def test_should_render_the_month_as_markdown() -> None:
    text = month_markdown(report(date(2026, 12, 15)), datetime(2026, 12, 15, 9, 30), datetime(2026, 12, 14, 20, 0))

    assert "## Resumo do mês (gerado)" in text
    assert "parcial, até 15/12" in text
    assert "| 20/12 | Mesada | R$ 550,00 | pago |" in text
    assert "| Alimentação | R$ 100,00 |" in text
    assert "financas painel" in text


def test_should_keep_markdown_tables_intact_and_names_unrepeated() -> None:
    builder = PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        [tx("carlos", NUBANK, date(2026, 12, 10), "70.00", "Transferência Recebida|CARLOS SANTOS", counterpart="CARLOS SANTOS")],
        [],
        parse_planning(BASE_PLANNING),
        Categorizer(CATEGORIES, []),
        date(2026, 12, 31),
    )

    text = month_markdown(month_report(builder, "2026-12"), datetime(2026, 12, 31, 9, 0), None)

    assert "| 10/12 | Transferência Recebida · CARLOS SANTOS | Nubank | R$ 70,00 | a revisar |" in text


def test_should_name_planned_income_after_its_plan_item() -> None:
    categories = {line.on: line.category for line in report(date(2026, 12, 31)).incomes}

    assert categories[date(2026, 12, 20)] == "plano: Mesada"


def test_should_not_name_a_gift_from_a_planned_person_after_a_plan_item() -> None:
    gift = tx("presente-vo", NUBANK, date(2026, 12, 3), "550.00", "Transferência Recebida|JOSE SILVA COSTA")
    builder = PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        [*DECEMBER, gift],
        [INTER_CLOSED, INTER_DECEMBER_BILL],
        parse_planning(BASE_PLANNING),
        Categorizer(CATEGORIES, [], [*DECEMBER, gift]),
        date(2026, 12, 31),
    )

    categories = {line.on: line.category for line in month_report(builder, "2026-12").incomes}

    assert categories[date(2026, 12, 3)] != "plano: Mesada"
    assert categories[date(2026, 12, 20)] == "plano: Mesada"
