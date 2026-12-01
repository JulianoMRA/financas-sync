"""Conferência da última fatura fechada de cada cartão com o total que o banco informa.

O Pluggy liga cada compra lançada à fatura dela (`billId`). O total de uma fatura fechada é um saldo
corrido: o total da anterior mais tudo o que entrou nesta (compras, créditos e pagamentos). Quando a
conta não fecha, o banco cobrou algo que o Open Finance não mandou, ou o contrário.
"""
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from financas_sync.bills import closing_month_of
from financas_sync.domain import Account, Bill, Transaction, month_label
from financas_sync.report import format_brl

TOLERANCE = Decimal("1.00")
ZERO = Decimal("0.00")


@dataclass(frozen=True)
class BillCheck:
    card: str
    month: str
    due_date: date
    bank_total: Decimal
    explained: Decimal

    @property
    def difference(self) -> Decimal:
        return self.bank_total - self.explained


def with_bill_months(transactions: list[Transaction], bills: list[Bill]) -> list[Transaction]:
    """Each posted transaction goes to the bill the bank tied it to; billForecastDate drifts once a bill closes."""
    months = {bill.id: closing_month_of(bill) for bill in bills}
    return [
        replace(transaction, bill_month=months[transaction.bill_id]) if transaction.bill_id in months else transaction
        for transaction in transactions
    ]


def is_untied(transaction: Transaction, month: str, start: date, end: date) -> bool:
    # Stored before the bill id was kept: the bill cannot be checked without knowing everything in it.
    return transaction.bill_id is None and transaction.bill_month == month and start < transaction.date <= end


def check_bill(card: str, previous: Bill, last: Bill, transactions: list[Transaction]) -> BillCheck | None:
    tied = [transaction for transaction in transactions if transaction.bill_id == last.id]
    month = closing_month_of(last)
    start, end = previous.closing_date or previous.due_date, last.closing_date or last.due_date
    if not tied or any(is_untied(transaction, month, start, end) for transaction in transactions):
        return None
    explained = previous.total + sum((transaction.amount for transaction in tied), ZERO)
    return BillCheck(card, month, last.due_date, last.total, explained)


def check_last_closed_bills(
    accounts: list[Account],
    bills: list[Bill],
    transactions: list[Transaction],
    nickname: Callable[[Account], str],
) -> list[BillCheck]:
    checks: list[BillCheck] = []
    for account in accounts:
        if not account.is_card:
            continue
        own = sorted((bill for bill in bills if bill.account_id == account.id), key=lambda bill: bill.due_date)
        if len(own) < 2:
            continue
        own_transactions = [transaction for transaction in transactions if transaction.account_id == account.id]
        check = check_bill(nickname(account), own[-2], own[-1], own_transactions)
        if check:
            checks.append(check)
    return checks


def brl(value: Decimal) -> str:
    return format_brl(float(value))


def bill_warning(check: BillCheck) -> str:
    label = f"{check.card} (fatura {month_label(check.month)}, vencimento {check.due_date:%d/%m})"
    if check.difference > ZERO:
        return (
            f"{label}: o banco cobrou {brl(check.bank_total)}, mas os lançamentos explicam {brl(check.explained)}. "
            f"Faltam {brl(check.difference)} que o Open Finance não mandou: confira o PDF da fatura."
        )
    return (
        f"{label}: os lançamentos somam {brl(check.explained)}, mas o banco cobrou {brl(check.bank_total)}. "
        f"Sobram {brl(-check.difference)} nos dados: confira o PDF da fatura."
    )


def bill_warnings(checks: list[BillCheck]) -> list[str]:
    return [bill_warning(check) for check in checks if abs(check.difference) > TOLERANCE]
