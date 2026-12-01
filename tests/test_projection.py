from datetime import date
from decimal import Decimal
from typing import Any

from financas_sync.categorize import Categorizer
from financas_sync.domain import Transaction
from financas_sync.painel import PainelBuilder
from financas_sync.planning import parse_planning
from financas_sync.projection import Projection, project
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


def projection(
    today: date, months: int, overrides: dict[str, Any] | None = None, transactions: list[Transaction] | None = None
) -> Projection:
    builder = PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        transactions if transactions is not None else BASE_TRANSACTIONS,
        [INTER_CLOSED],
        parse_planning({**BASE_PLANNING, **(overrides or {})}),
        Categorizer(CATEGORIES, []),
        today,
    )
    return project(builder, months)


def test_should_start_from_what_is_free_at_the_end_of_the_current_month() -> None:
    result = projection(date(2026, 12, 10), 2)

    assert result.current == "2026-12"
    assert result.start == Decimal("2206.20")
    assert [row.label for row in result.rows] == ["2027-01", "2027-02"]


def test_should_break_each_month_into_its_parts() -> None:
    january = projection(date(2026, 12, 10), 1).rows[0]

    assert january.incomes == Decimal("1850.00")  # bolsa + mesada
    assert january.outflows == Decimal("243.80")  # gasolina + iCloud + YouTube
    assert january.reserve == Decimal("200.00")
    assert january.free == Decimal("1406.20")
    assert january.carry == Decimal("3612.40")


def test_should_match_the_next_month_used_by_the_painel() -> None:
    overrides = {
        "orcamento": [{"de": "2027-01", "limites": [{"nome": "Alimentação", "valor": 1000}]}],
        "planejado": [{"nome": "Viagem", "valor": 2000, "data": "2027-01-05"}],
    }

    january = projection(date(2026, 12, 10), 1, overrides).rows[0]

    assert (january.planned, january.budget) == (Decimal("2000.00"), Decimal("1000.00"))
    assert january.slack == Decimal("-1593.80")
    assert january.carry == Decimal("612.40")  # same as the painel's can_spend in this scenario


def test_should_charge_future_legacy_card_installments_in_the_month_their_bill_closes() -> None:
    future = tx("gpu", INTER_CARD, date(2026, 5, 13), "122.49", "GPU 9/12", bill_month="2027-02", installment_number=9, total_installments=12)

    rows = projection(date(2026, 12, 10), 3, transactions=[*BASE_TRANSACTIONS, future]).rows

    assert [row.bills for row in rows] == [Decimal("0.00"), Decimal("122.49"), Decimal("0.00")]


def test_should_point_to_the_lowest_month() -> None:
    overrides = {"planejado": [{"nome": "Notebook", "valor": 6000, "data": "2027-02-10"}]}

    result = projection(date(2026, 12, 10), 4, overrides)

    assert result.lowest is not None
    assert result.lowest.label == "2027-02"
    assert result.lowest.carry == Decimal("2206.20") + 2 * Decimal("1406.20") - Decimal("6000.00")


def test_should_stop_recurring_items_after_their_last_month() -> None:
    overrides = {"saida": [{"nome": "Academia", "valor": 54, "dia": 19, "ate": "2027-01"}]}

    rows = projection(date(2026, 12, 10), 2, overrides).rows

    assert rows[0].outflows - rows[1].outflows == Decimal("54.00")
