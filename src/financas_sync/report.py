from dataclasses import dataclass, field
from datetime import date
from typing import Any

JsonObject = dict[str, Any]


@dataclass
class AccountData:
    account: JsonObject
    transactions: list[JsonObject] = field(default_factory=list)
    bills: list[JsonObject] = field(default_factory=list)


def format_brl(value: float) -> str:
    sign = "-" if value < 0 else ""
    integer_part, decimal_part = f"{abs(value):,.2f}".split(".")
    return f"{sign}R$ {integer_part.replace(',', '.')},{decimal_part}"


def summarize(accounts: list[AccountData]) -> str:
    card_count = sum(1 for data in accounts if data.account.get("type") == "CREDIT")
    bank_count = len(accounts) - card_count
    transaction_count = sum(len(data.transactions) for data in accounts)
    return (
        f"{bank_count} {'conta' if bank_count == 1 else 'contas'}, "
        f"{card_count} {'cartão' if card_count == 1 else 'cartões'}, "
        f"{transaction_count} {'transação' if transaction_count == 1 else 'transações'}"
    )


def render_report(date_from: date, date_to: date, accounts: list[AccountData]) -> str:
    lines = [f"# Export Pluggy · {date_from.isoformat()} a {date_to.isoformat()}", ""]
    for account_data in accounts:
        lines.extend(render_account(account_data))
    return "\n".join(lines)


def render_account(account_data: AccountData) -> list[str]:
    account = account_data.account
    lines = [
        f"## {account.get('name', 'Conta')} ({account.get('type', '?')} / {account.get('subtype', '?')})",
        f"- Saldo: {format_brl(account.get('balance') or 0)}",
    ]
    credit_data = account.get("creditData")
    if credit_data:
        lines.append(f"- Limite disponível: {format_brl(credit_data.get('availableCreditLimit') or 0)}")
        lines.append(
            f"- Fechamento: {to_day(credit_data.get('balanceCloseDate'))} · Vencimento: {to_day(credit_data.get('balanceDueDate'))}"
        )
    lines.extend(["", "### Transações"])
    lines.extend(render_transactions(account_data.transactions))
    if account_data.bills:
        lines.extend(["", "### Faturas"])
        lines.extend(render_bills(account_data.bills))
    lines.append("")
    return lines


def render_transactions(transactions: list[JsonObject]) -> list[str]:
    if not transactions:
        return ["Sem transações no período."]
    rows = ["| Data | Descrição | Categoria (Pluggy) | Tipo | Valor |", "|---|---|---|---|---|"]
    for transaction in sorted(transactions, key=lambda item: item.get("date", "")):
        rows.append(
            "| {day} | {description} | {category} | {kind} | {amount} |".format(
                day=to_day(transaction.get("date")),
                description=escape_cell(transaction.get("description", "")),
                category=escape_cell(transaction.get("category") or "-"),
                kind=transaction.get("type", "-"),
                amount=format_brl(transaction.get("amount") or 0),
            )
        )
    return rows


def render_bills(bills: list[JsonObject]) -> list[str]:
    rows = ["| Vencimento | Fechamento | Total |", "|---|---|---|"]
    for bill in sorted(bills, key=lambda item: item.get("dueDate", ""), reverse=True):
        rows.append(
            f"| {to_day(bill.get('dueDate'))} | {to_day(bill.get('billClosingDate'))} | {format_brl(bill.get('totalAmount') or 0)} |"
        )
    return rows


def to_day(iso_datetime: str | None) -> str:
    return iso_datetime[:10] if iso_datetime else "-"


def escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
