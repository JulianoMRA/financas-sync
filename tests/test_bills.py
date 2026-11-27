from datetime import date
from decimal import Decimal

from financas_sync.bills import card_status, is_card_payment
from financas_sync.domain import Account, Bill, Transaction

CARD = Account(id="card", item_id="item", kind="CREDIT", name="GOLD", number="1111", balance=Decimal("0"))


def charge(amount: str, bill_month: str, description: str = "COMPRA", category: str | None = None) -> Transaction:
    return Transaction(
        id=f"{description}-{amount}-{bill_month}",
        account_id="card",
        date=date(2026, 11, 25),
        description=description,
        amount=Decimal(amount),
        pluggy_category=category,
        bill_month=bill_month,
    )


def closed_bill(due: date, total: str, paid: str, closing: date | None = None) -> Bill:
    return Bill(id=f"bill-{due}", account_id="card", due_date=due, closing_date=closing, total=Decimal(total), paid=Decimal(paid))


def test_should_detect_card_payments_by_category_operation_or_description() -> None:
    assert is_card_payment(charge("-907.71", "2026-12", "Pagamento recebido", "Credit card payment"))
    assert is_card_payment(charge("-709.28", "2026-12", "PAGAMENTO ON LINE", "Shopping"))
    assert not is_card_payment(charge("-208.12", "2026-11", "Estorno de compra"))
    assert not is_card_payment(charge("11.40", "2027-01", "AMAZON"))


def test_should_report_what_is_left_of_a_partially_paid_closed_bill() -> None:
    status = card_status(
        CARD,
        "Inter Gold",
        1,
        24,
        True,
        [closed_bill(date(2026, 11, 1), "1249.61", "1249.61", date(2026, 10, 23)), closed_bill(date(2026, 12, 1), "3158.92", "709.28", date(2026, 11, 23))],
        [charge("3000.00", "2026-11"), charge("-709.28", "2026-12", "PAGAMENTO ON LINE"), charge("11.40", "2026-12"), charge("11.40", "2027-01")],
    )

    assert status.last_closed.remaining == Decimal("2449.64")
    assert [(bill.month, bill.amount) for bill in status.open_bills] == [("2026-12", Decimal("11.40")), ("2027-01", Decimal("11.40"))]
    assert status.open_bills[0].due_date == date(2027, 1, 1)
    assert status.open_bills[0].closing_date == date(2026, 12, 24)
    assert status.total_debt == Decimal("2472.44")
    assert [(bill.month, bill.closed, bill.amount) for bill in status.payable()][0] == ("2026-11", True, Decimal("2449.64"))


def test_should_apply_payments_beyond_the_closed_bill_to_the_next_bill() -> None:
    status = card_status(
        CARD,
        "Nubank Gold",
        22,
        15,
        False,
        [closed_bill(date(2026, 11, 23), "907.71", "1916.54")],
        [
            charge("1008.83", "2026-12", "Parcelas antecipadas"),
            charge("39.90", "2026-12", "Organizze 1/12"),
            charge("-1916.54", "2026-12", "Pagamento recebido", "Credit card payment"),
            charge("299.91", "2026-11", "Compra da fatura fechada"),
        ],
    )

    assert status.last_closed.remaining == Decimal("0.00")
    assert [(bill.month, bill.amount) for bill in status.open_bills] == [("2026-12", Decimal("39.90"))]
    assert status.open_bills[0].due_date == date(2026, 12, 22)


def test_should_count_refunds_as_negative_charges_of_the_open_bill() -> None:
    status = card_status(
        CARD,
        "Nubank Gold",
        22,
        15,
        False,
        [],
        [charge("39.90", "2026-12", "Organizze 1/12"), charge("-39.90", "2026-12", "Estorno Organizze")],
    )

    assert status.total_debt == Decimal("0.00")


def test_should_trust_card_payments_posted_after_closing_when_the_bill_lags() -> None:
    lagging = Bill(id="b", account_id="card", due_date=date(2026, 12, 1), closing_date=date(2026, 11, 23), total=Decimal("3158.92"), paid=Decimal("709.28"))
    payment = Transaction(
        id="pay",
        account_id="card",
        date=date(2026, 12, 1),
        description="PAGAMENTO ON LINE",
        amount=Decimal("-2449.64"),
        bill_month="2026-12",
    )
    earlier = Transaction(
        id="pay-1",
        account_id="card",
        date=date(2026, 11, 25),
        description="PAGAMENTO ON LINE",
        amount=Decimal("-709.28"),
        bill_month="2026-12",
    )

    status = card_status(CARD, "Inter Gold", 1, 24, True, [lagging], [earlier, payment])

    assert status.last_closed.remaining == Decimal("0.00")
