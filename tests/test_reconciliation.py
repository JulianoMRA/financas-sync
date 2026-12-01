from datetime import date
from decimal import Decimal

from financas_sync.domain import Account, Bill, Transaction
from financas_sync.reconciliation import bill_warnings, check_last_closed_bills, with_bill_months

CARD = Account(id="card", item_id="i1", kind="CREDIT", name="gold", number="1111", balance=Decimal("0.00"))
CHECKING = Account(id="bank", item_id="i1", kind="BANK", name="Conta", number="1", balance=Decimal("0.00"))
OCTOBER = Bill(
    id="b-oct", account_id="card", due_date=date(2026, 10, 22), closing_date=date(2026, 10, 15),
    total=Decimal("727.98"), paid=Decimal("727.98"),
)
NOVEMBER = Bill(
    id="b-nov", account_id="card", due_date=date(2026, 11, 23), closing_date=date(2026, 11, 15),
    total=Decimal("907.71"), paid=Decimal("907.71"),
)


def card_tx(tx_id: str, day: date, amount: str, bill_id: str | None = "b-nov", bill_month: str = "2026-11") -> Transaction:
    return Transaction(
        id=tx_id, account_id="card", date=day, description=tx_id, amount=Decimal(amount), bill_month=bill_month, bill_id=bill_id
    )


def nickname(account: Account) -> str:
    return "Cartao Roxo"


def november(purchases: str) -> list[Transaction]:
    return [
        card_tx("pagamento", date(2026, 10, 20), "-1293.79"),
        card_tx("compras", date(2026, 10, 25), purchases),
    ]


def test_should_place_a_posted_transaction_in_the_bill_the_bank_says() -> None:
    transactions = [
        card_tx("fechada", date(2026, 10, 10), "50.00", bill_id="b-oct", bill_month="2026-11"),
        card_tx("aberta", date(2026, 11, 20), "30.00", bill_id=None, bill_month="2026-12"),
        card_tx("desconhecida", date(2026, 11, 20), "20.00", bill_id="b-outra", bill_month="2026-12"),
    ]

    fixed = with_bill_months(transactions, [OCTOBER, NOVEMBER])

    assert [(transaction.id, transaction.bill_month) for transaction in fixed] == [
        ("fechada", "2026-10"),
        ("aberta", "2026-12"),
        ("desconhecida", "2026-12"),
    ]


def test_should_accept_a_bill_that_adds_up_as_a_running_balance() -> None:
    checks = check_last_closed_bills([CARD, CHECKING], [OCTOBER, NOVEMBER], november("1473.52"), nickname)

    assert [(check.card, check.month, check.bank_total, check.explained) for check in checks] == [
        ("Cartao Roxo", "2026-11", Decimal("907.71"), Decimal("907.71"))
    ]
    assert bill_warnings(checks) == []


def test_should_point_out_what_the_bank_charged_beyond_the_transactions() -> None:
    checks = check_last_closed_bills([CARD], [OCTOBER, NOVEMBER], november("1293.52"), nickname)

    assert checks[0].difference == Decimal("180.00")
    [warning] = bill_warnings(checks)
    assert "Cartao Roxo" in warning and "nov/2026" in warning
    assert "R$ 180,00" in warning and "PDF" in warning


def test_should_point_out_transactions_the_bank_did_not_charge() -> None:
    checks = check_last_closed_bills([CARD], [OCTOBER, NOVEMBER], november("1500.00"), nickname)

    [warning] = bill_warnings(checks)
    assert "R$ 26,48" in warning


def test_should_tolerate_cents_of_rounding() -> None:
    checks = check_last_closed_bills([CARD], [OCTOBER, NOVEMBER], november("1473.00"), nickname)

    assert bill_warnings(checks) == []


def test_should_not_check_a_bill_with_transactions_that_came_without_their_bill() -> None:
    incomplete = [*november("1293.52"), card_tx("antiga", date(2026, 10, 30), "180.00", bill_id=None)]

    assert check_last_closed_bills([CARD], [OCTOBER, NOVEMBER], incomplete, nickname) == []


def test_should_still_check_when_next_bill_installments_post_on_the_closing_day() -> None:
    with_next = [*november("1473.52"), card_tx("parcela", date(2026, 11, 15), "44.23", bill_id=None, bill_month="2026-12")]

    checks = check_last_closed_bills([CARD], [OCTOBER, NOVEMBER], with_next, nickname)

    assert [check.difference for check in checks] == [Decimal("0.00")]


def test_should_not_check_without_the_previous_bill_or_any_transaction_tied_to_the_bill() -> None:
    assert check_last_closed_bills([CARD], [NOVEMBER], november("1473.52"), nickname) == []
    assert check_last_closed_bills([CARD], [OCTOBER, NOVEMBER], [], nickname) == []
