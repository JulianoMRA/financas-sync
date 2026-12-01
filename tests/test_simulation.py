from datetime import date
from decimal import Decimal

import pytest

from financas_sync.categorize import Categorizer
from financas_sync.painel import PainelBuilder
from financas_sync.planning import Planning, parse_planning
from financas_sync.simulation import Scenario, SimulationError, apply_scenario, simulate
from tests.test_painel import (
    BASE_PLANNING,
    BASE_TRANSACTIONS,
    CATEGORIES,
    INTER_CARD,
    INTER_CLOSED,
    NUBANK,
    NUBANK_CARD,
)

TODAY = date(2026, 12, 10)
PLANNING = parse_planning(BASE_PLANNING)


def builder_for(planning: Planning) -> PainelBuilder:
    return PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD], BASE_TRANSACTIONS, [INTER_CLOSED], planning, Categorizer(CATEGORIES, []), TODAY
    )


def slack_change(scenario: Scenario, months: int = 5) -> dict[str, Decimal]:
    result = simulate(builder_for, PLANNING, scenario, months)
    return {row.label: row.after.slack - row.before.slack for row in result.rows if row.after.slack != row.before.slack}


def test_should_take_a_one_off_purchase_from_its_month() -> None:
    assert slack_change(Scenario("Notebook", Decimal("1000"), on=date(2027, 2, 10))) == {"2027-02": Decimal("-1000.00")}


def test_should_split_a_card_purchase_into_installments_paid_on_each_due_date() -> None:
    scenario = Scenario("PS5", Decimal("1200"), on=date(2027, 1, 20), installments=3, card="Nubank Gold")

    assert slack_change(scenario) == {
        "2027-02": Decimal("-400.00"),
        "2027-03": Decimal("-400.00"),
        "2027-04": Decimal("-400.00"),
    }


def test_should_put_the_rounding_cents_in_the_last_installment() -> None:
    planning = apply_scenario(PLANNING, Scenario("Fone", Decimal("1000"), on=date(2027, 1, 5), installments=3), TODAY)

    assert [item.amount for item in planning.planned] == [Decimal("333.33"), Decimal("333.33"), Decimal("333.34")]
    assert [item.on for item in planning.planned] == [date(2027, 1, 22), date(2027, 2, 22), date(2027, 3, 22)]


def test_should_repeat_a_monthly_outflow_until_its_last_month() -> None:
    scenario = Scenario("Academia", Decimal("100"), on=date(2027, 2, 5), monthly=True, until="2027-03")

    assert slack_change(scenario) == {"2027-02": Decimal("-100.00"), "2027-03": Decimal("-100.00")}


def test_should_add_a_one_off_income() -> None:
    assert slack_change(Scenario("Freela", Decimal("800"), on=date(2027, 3, 15), income=True)) == {"2027-03": Decimal("800.00")}


def test_should_show_how_the_lowest_point_moves() -> None:
    result = simulate(builder_for, PLANNING, Scenario("Notebook", Decimal("6000"), on=date(2027, 2, 10)), 4)

    assert result.before.lowest is not None and result.after.lowest is not None
    assert result.after.lowest.label == "2027-02"
    assert result.after.lowest.carry == result.before.rows[1].carry - Decimal("6000.00")


def test_should_refuse_installments_on_an_unknown_card() -> None:
    with pytest.raises(SimulationError, match="Cartão"):
        apply_scenario(PLANNING, Scenario("PS5", Decimal("1200"), on=date(2027, 1, 20), installments=3, card="Itaú"), TODAY)


def test_should_refuse_a_purchase_in_the_past() -> None:
    with pytest.raises(SimulationError, match="passou"):
        apply_scenario(PLANNING, Scenario("Notebook", Decimal("1000"), on=date(2026, 11, 1)), TODAY)
