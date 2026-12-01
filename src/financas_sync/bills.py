import calendar
import re
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from financas_sync.domain import Account, Bill, Transaction
from financas_sync.planning import CardConfig

PAYMENT_CATEGORIES = {"Credit card payment"}
PAYMENT_OPERATIONS = {"PAGAMENTO_FATURA"}
ZERO = Decimal("0.00")
INSTALLMENT_SUFFIX = re.compile(r"\s*\d{1,2}/\d{1,2}\s*$")


@dataclass(frozen=True)
class OpenBill:
    month: str
    closing_date: date
    due_date: date
    amount: Decimal


@dataclass(frozen=True)
class PayableBill:
    month: str
    closing_date: date
    due_date: date
    amount: Decimal
    closed: bool


@dataclass(frozen=True)
class CardStatus:
    account: Account
    nickname: str
    legacy: bool
    last_closed: Bill | None
    open_bills: tuple[OpenBill, ...] = field(default_factory=tuple)

    @property
    def total_debt(self) -> Decimal:
        closed = self.last_closed.remaining if self.last_closed else ZERO
        return closed + sum((bill.amount for bill in self.open_bills), ZERO)

    def payable(self) -> list[PayableBill]:
        bills: list[PayableBill] = []
        closed = self.last_closed
        if closed and closed.remaining > ZERO:
            closing = closed.closing_date or closed.due_date
            bills.append(PayableBill(closing.strftime("%Y-%m"), closing, closed.due_date, closed.remaining, True))
        bills.extend(
            PayableBill(bill.month, bill.closing_date, bill.due_date, bill.amount, False)
            for bill in self.open_bills
            if bill.amount > ZERO
        )
        return bills


def is_card_payment(transaction: Transaction) -> bool:
    if transaction.amount >= 0:
        return False
    if transaction.pluggy_category in PAYMENT_CATEGORIES or transaction.operation_type in PAYMENT_OPERATIONS:
        return True
    return transaction.description.strip().upper().startswith("PAGAMENTO")


def due_date_for(closing_month: str, due_day: int, closing_day: int) -> date:
    # Pluggy's billForecastDate is the closing month; the bill is due the next month when it is due before it closes.
    year, month_number = (int(part) for part in closing_month.split("-"))
    if due_day <= closing_day:
        year, month_number = (year + 1, 1) if month_number == 12 else (year, month_number + 1)
    last_day = calendar.monthrange(year, month_number)[1]
    return date(year, month_number, min(due_day, last_day))


def closing_date_for(closing_month: str, closing_day: int) -> date:
    year, month_number = (int(part) for part in closing_month.split("-"))
    return date(year, month_number, min(closing_day, calendar.monthrange(year, month_number)[1]))


def closing_month_of(bill: Bill) -> str:
    return (bill.closing_date or bill.due_date).strftime("%Y-%m")


def with_posted_payments(bill: Bill, transactions: list[Transaction]) -> Bill:
    # Pluggy may refresh the bill after the account, so payments already posted on the card also count.
    since = bill.closing_date or bill.due_date
    posted = -sum(
        (tx.amount for tx in transactions if tx.account_id == bill.account_id and tx.date >= since and is_card_payment(tx)),
        ZERO,
    )
    return replace(bill, paid=max(bill.paid, posted))


def card_status(
    account: Account,
    nickname: str,
    due_day: int,
    closing_day: int,
    legacy: bool,
    bills: list[Bill],
    transactions: list[Transaction],
) -> CardStatus:
    own_bills = sorted((bill for bill in bills if bill.account_id == account.id), key=lambda bill: bill.due_date)
    last_closed = with_posted_payments(own_bills[-1], transactions) if own_bills else None
    closed_month = closing_month_of(last_closed) if last_closed else ""
    charges: dict[str, Decimal] = {}
    for transaction in transactions:
        if transaction.account_id != account.id or not transaction.bill_month or is_card_payment(transaction):
            continue
        if transaction.bill_month > closed_month:
            charges[transaction.bill_month] = charges.get(transaction.bill_month, ZERO) + transaction.amount
    # Payments beyond the closed bill (early payments, anticipated installments) count against the next bills.
    credit = last_closed.overpaid if last_closed else ZERO
    open_bills: list[OpenBill] = []
    for month in sorted(charges):
        amount = charges[month]
        applied = min(credit, max(amount, ZERO))
        credit -= applied
        open_bills.append(
            OpenBill(
                month,
                closing_date_for(month, closing_day),
                due_date_for(month, due_day, closing_day),
                amount - applied,
            )
        )
    return CardStatus(account, nickname, legacy, last_closed, tuple(open_bills))


def is_installment(transaction: Transaction) -> bool:
    return (transaction.total_installments or 0) > 1 and transaction.bill_month is not None


def anticipated_installments(transactions: list[Transaction]) -> set[str]:
    # An anticipation posts several installments of one purchase on the same bill; all but the earliest are old debt paid early.
    groups: dict[tuple[str, str, Decimal, int | None, str | None], list[Transaction]] = {}
    for transaction in transactions:
        if not is_installment(transaction):
            continue
        purchase = INSTALLMENT_SUFFIX.sub("", transaction.description).strip().lower()
        key = (transaction.account_id, purchase, transaction.amount, transaction.total_installments, transaction.bill_month)
        groups.setdefault(key, []).append(transaction)
    anticipated: set[str] = set()
    for group in groups.values():
        earliest = min(transaction.installment_number or 0 for transaction in group)
        anticipated.update(transaction.id for transaction in group if (transaction.installment_number or 0) > earliest)
    return anticipated


def card_closing_month(card: CardConfig, on: date) -> str:
    """Closing month of the bill that a charge made on `on` falls in."""
    year, month_number = on.year, on.month
    if on.day > card.closing_day:
        year, month_number = (year + 1, 1) if month_number == 12 else (year, month_number + 1)
    return f"{year:04d}-{month_number:02d}"


def card_due_date(card: CardConfig, on: date) -> date:
    """Due date of the bill that a charge made on `on` falls in."""
    return due_date_for(card_closing_month(card, on), card.due_day, card.closing_day)
