from datetime import date
from decimal import Decimal
from typing import Any

from financas_sync.categorize import Categorizer
from financas_sync.forecast import CONFIRMED, EXPECTED, BillForecast, bill_forecasts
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
)


def forecasts(today: date, until: date, overrides: dict[str, Any] | None = None) -> list[BillForecast]:
    builder = PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        BASE_TRANSACTIONS,
        [INTER_CLOSED],
        parse_planning({**BASE_PLANNING, **(overrides or {})}),
        Categorizer(CATEGORIES, []),
        today,
    )
    return bill_forecasts(builder, until)


def summary(forecast: BillForecast) -> tuple[str, date, Decimal, list[tuple[str, Decimal]], Decimal]:
    expected = [(charge.name, charge.amount) for charge in forecast.expected]
    return forecast.label, forecast.due_date, forecast.confirmed, expected, forecast.total


def test_should_split_each_bill_into_what_the_bank_posted_and_what_the_plan_expects() -> None:
    result = forecasts(date(2026, 12, 10), date(2027, 1, 31))

    assert [summary(forecast) for forecast in result] == [
        ("Inter Gold (fatura dez/2026)", date(2027, 1, 1), Decimal("300.00"), [("YouTube", Decimal("26.90"))], Decimal("326.90")),
        ("Nubank Gold (fatura jan/2027)", date(2027, 1, 22), Decimal("166.90"), [("iCloud", Decimal("66.90"))], Decimal("233.80")),
    ]
    assert {forecast.situation for forecast in result} == {f"{CONFIRMED} + {EXPECTED}"}


def test_should_open_a_bill_with_only_expected_charges_when_the_bank_has_nothing_in_it_yet() -> None:
    planned = {"planejado": [{"nome": "Passagens", "valor": 360, "data": "2026-12-08", "cartao": "Nubank Gold"}]}

    result = forecasts(date(2026, 12, 1), date(2026, 12, 31), planned)

    assert [summary(forecast) for forecast in result] == [
        ("Nubank Gold (fatura dez/2026)", date(2026, 12, 22), Decimal("0.00"), [("Passagens", Decimal("360.00"))], Decimal("360.00")),
    ]
    assert result[0].situation == EXPECTED


def test_should_put_a_card_charge_left_from_last_month_in_the_bill_still_open() -> None:
    late = {"assinatura": [{"nome": "Claro", "valor": 64.90, "dia": 28, "cartao": "Nubank Gold", "padrao": "CLARO", "ate": "2026-11"}]}

    before_closing = forecasts(date(2026, 12, 1), date(2027, 1, 31), late)
    after_closing = forecasts(date(2026, 12, 18), date(2027, 1, 31), late)

    def claro(result: list[BillForecast]) -> list[tuple[date, Decimal]]:
        return [(forecast.due_date, charge.amount) for forecast in result for charge in forecast.expected if charge.name == "Claro"]

    assert claro(before_closing) == [(date(2026, 12, 22), Decimal("64.90"))]
    # The December bill closed on the 15th: if the charge posts now, it falls in January's.
    assert claro(after_closing) == [(date(2027, 1, 22), Decimal("64.90"))]


def test_should_call_a_bill_confirmed_when_the_plan_expects_nothing_else_in_it() -> None:
    result = forecasts(date(2026, 12, 10), date(2027, 1, 1), {"assinatura": []})

    assert [(forecast.label, forecast.total, forecast.situation) for forecast in result] == [
        ("Inter Gold (fatura dez/2026)", Decimal("300.00"), CONFIRMED),
    ]


def test_should_leave_out_bills_due_after_the_horizon_and_items_not_on_a_card() -> None:
    planned = {"planejado": [{"nome": "Roupa", "valor": 300, "data": "2026-12-20", "cartao": "Nubank Gold"}]}

    result = forecasts(date(2026, 12, 10), date(2026, 12, 31), planned)

    assert result == []
