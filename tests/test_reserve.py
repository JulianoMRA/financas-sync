from datetime import date
from decimal import Decimal

from financas_sync.domain import Investment
from financas_sync.planning import parse_planning
from financas_sync.reserve import reserve_status

PLANNING = parse_planning({"reserva": [{"de": "2027-01", "valor": 200}, {"de": "2027-02", "valor": 400}]})


def investment(investment_id: str, balance: str, status: str = "ACTIVE") -> Investment:
    return Investment(investment_id, "item-nu", "CDB - NU FINANCEIRA", "FIXED_INCOME", "CDB", Decimal(balance), status)


def test_should_sum_what_is_invested_and_compare_with_the_plan_to_date() -> None:
    status = reserve_status(
        [investment("a", "620.50"), investment("b", "0", "TOTAL_WITHDRAWAL")], PLANNING, Decimal("150.00"), "2027-03"
    )

    assert status.balance == Decimal("620.50")
    assert status.planned_to_date == Decimal("1000.00")  # 200 + 400 + 400
    assert status.gap == Decimal("379.50")
    assert (status.applied_this_month, status.planned_this_month) == (Decimal("150.00"), Decimal("400.00"))


def test_should_have_no_plan_before_the_first_reserve_month() -> None:
    status = reserve_status([], PLANNING, Decimal("0.00"), "2026-12")

    assert (status.planned_to_date, status.planned_this_month, status.gap) == (Decimal("0.00"), Decimal("0.00"), Decimal("0.00"))


def test_should_never_report_a_negative_gap_when_ahead_of_the_plan() -> None:
    assert reserve_status([investment("a", "900")], PLANNING, Decimal("0"), "2027-01").gap == Decimal("0.00")


def test_should_count_months_across_years() -> None:
    planning = parse_planning({"reserva": [{"de": "2026-11", "valor": 100}]})

    assert reserve_status([], planning, Decimal("0"), "2027-02").planned_to_date == Decimal("400.00")


def test_should_ignore_the_day_of_the_month() -> None:
    assert reserve_status([], PLANNING, Decimal("0"), date(2027, 2, 15).strftime("%Y-%m")).planned_to_date == Decimal("600.00")
