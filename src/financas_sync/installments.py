"""Parcelas futuras que o banco não mandou, deduzidas das parcelas já vistas.

O Nubank só mostra cada parcela quando ela é lançada, e o Inter às vezes deixa de mandar as
futuras de uma compra. Sem isso, as faturas dos próximos meses ficam menores do que serão.
Cada parcela deduzida vira um gasto planejado no cartão, datado dentro da fatura em que cai,
e some sozinha quando a parcela real aparece (a dedução é refeita a cada comando).
"""
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from financas_sync.bills import INSTALLMENT_SUFFIX, closing_date_for, closing_month_of, is_card_payment
from financas_sync.domain import Account, Bill, Transaction
from financas_sync.planning import CardConfig, Planned, Planning

INFERRED_LABEL = "(parcela deduzida)"
# Parcelas da mesma compra variam alguns centavos (a primeira leva o arredondamento).
SAME_PURCHASE_TOLERANCE = Decimal("0.10")


@dataclass(frozen=True)
class InferredInstallment:
    account_id: str
    purchase: str
    number: int
    total: int
    amount: Decimal
    bill_month: str


def shift_month(month: str, delta: int) -> str:
    year, month_number = (int(part) for part in month.split("-"))
    index = year * 12 + (month_number - 1) + delta
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def purchase_name(description: str) -> str:
    return re.sub(r"\s+", " ", INSTALLMENT_SUFFIX.sub("", description)).strip()


def is_open_installment(transaction: Transaction) -> bool:
    return (
        (transaction.total_installments or 0) > 1
        and transaction.installment_number is not None
        and transaction.bill_month is not None
        and transaction.amount > 0
    )


def is_refund(transaction: Transaction) -> bool:
    return transaction.amount < 0 and not is_card_payment(transaction) and not transaction.description.strip().lower().startswith("desconto")


def was_refunded(installment: Transaction, credits: list[Transaction]) -> bool:
    return any(-credit.amount == installment.amount and credit.date >= installment.date for credit in credits)


def sent_elsewhere(installments: list[Transaction], number: int, total: int, amount: Decimal, since: str) -> int:
    """How many installments `number/total` of this value the bank already sent, under any description."""
    return sum(
        1
        for transaction in installments
        if transaction.installment_number == number
        and transaction.total_installments == total
        and abs(transaction.amount - amount) <= SAME_PURCHASE_TOLERANCE
        and (transaction.bill_month or "") >= since
    )


def missing_installments(transactions: list[Transaction], last_closed: dict[str, str]) -> list[InferredInstallment]:
    """Installments still to come that no transaction covers, only for bills after the last closed one.

    The latest bill of a purchase holds its most advanced installment (anticipations and odd tags put
    several there), so that one tells how far the purchase went. Identical purchases bought together show
    up as copies of the same installment, and each copy gets its own inferred installments. Two purchases
    of the same store, with the same number of installments, at different stages in the same bill are read
    as one: the bank data cannot tell them apart from an anticipation.
    """
    families: dict[tuple[str, str, int], list[Transaction]] = defaultdict(list)
    installments: dict[str, list[Transaction]] = defaultdict(list)
    credits: dict[str, list[Transaction]] = defaultdict(list)
    for transaction in transactions:
        if is_refund(transaction):
            credits[transaction.account_id].append(transaction)
        if is_open_installment(transaction):
            installments[transaction.account_id].append(transaction)
            key = (transaction.account_id, purchase_name(transaction.description).lower(), transaction.total_installments or 0)
            families[key].append(transaction)
    inferred: list[InferredInstallment] = []
    for (account_id, _, total), group in families.items():
        latest = max(transaction.bill_month or "" for transaction in group)
        in_latest = [transaction for transaction in group if transaction.bill_month == latest]
        top = max(transaction.installment_number or 0 for transaction in in_latest)
        copies = [transaction for transaction in in_latest if transaction.installment_number == top]
        if top >= total or was_refunded(copies[0], credits[account_id]):
            continue
        for number in range(top + 1, total + 1):
            month = shift_month(latest, number - top)
            if month <= last_closed.get(account_id, ""):
                continue
            already = sent_elsewhere(installments[account_id], number, total, copies[0].amount, latest)
            inferred.extend(
                InferredInstallment(account_id, purchase_name(copy.description), number, total, copy.amount, month)
                for copy in copies[already:]
            )
    return sorted(inferred, key=lambda item: (item.purchase, item.amount, item.number))


def inferred_planned(inferred: list[InferredInstallment], cards: dict[str, CardConfig], today: date) -> list[Planned]:
    planned: list[Planned] = []
    for item in inferred:
        card = cards.get(item.account_id)
        if card is None:
            continue
        closing = closing_date_for(item.bill_month, card.closing_day)
        if card.legacy:
            # A legacy card weighs in the month its bill closes, so the installment goes on that month's first day.
            first = closing.replace(day=1)
        else:
            # A regular card counts the charge when the bank posts it, right after the previous bill closes.
            first = closing_date_for(shift_month(item.bill_month, -1), card.closing_day) + timedelta(days=1)
        on = min(max(first, today), closing)
        planned.append(Planned(f"{item.purchase} {item.number}/{item.total} {INFERRED_LABEL}", item.amount, on, None, card.nickname))
    return planned


def known_cards(planning: Planning, accounts: list[Account]) -> dict[str, CardConfig]:
    cards: dict[str, CardConfig] = {}
    for account in accounts:
        card = planning.card(account.number) if account.is_card else None
        if card:
            cards[account.id] = card
    return cards


def last_closed_months(bills: list[Bill], cards: dict[str, CardConfig], today: date) -> dict[str, str]:
    months = {account_id: shift_month(today.strftime("%Y-%m"), -1) for account_id in cards}
    for bill in sorted(bills, key=lambda bill: bill.due_date):
        if bill.account_id in cards:
            months[bill.account_id] = closing_month_of(bill)
    return months


def inferred_installments(
    planning: Planning, accounts: list[Account], transactions: list[Transaction], bills: list[Bill], today: date
) -> list[InferredInstallment]:
    cards = known_cards(planning, accounts)
    own = [transaction for transaction in transactions if transaction.account_id in cards]
    return missing_installments(own, last_closed_months(bills, cards, today))


def with_inferred_installments(
    planning: Planning, accounts: list[Account], transactions: list[Transaction], bills: list[Bill], today: date
) -> Planning:
    inferred = inferred_installments(planning, accounts, transactions, bills, today)
    extra = inferred_planned(inferred, known_cards(planning, accounts), today)
    return replace(planning, planned=(*planning.planned, *extra))


def inference_warning(inferred: list[InferredInstallment]) -> str | None:
    purchases: dict[tuple[str, str, int, Decimal], list[InferredInstallment]] = defaultdict(list)
    for item in inferred:
        purchases[(item.account_id, item.purchase, item.total, item.amount)].append(item)
    if not purchases:
        return None
    parts = []
    for (_, purchase, total, _), items in sorted(purchases.items(), key=lambda entry: entry[0][1]):
        numbers = sorted({item.number for item in items})
        span = f"{numbers[0]}/{total}" if len(numbers) == 1 else f"{numbers[0]} a {numbers[-1]}/{total}"
        copies = len(items) // len(numbers)
        parts.append(f"{purchase}, {span}" + (f" ({copies} compras)" if copies > 1 else ""))
    return f"Parcelas deduzidas (o banco não mandou as futuras): {'; '.join(parts)}. Elas entram como esperado nas faturas."
