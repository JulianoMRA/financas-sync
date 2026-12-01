from datetime import date, timedelta
from typing import Any

from financas_sync.domain import amount_in_account_currency
from financas_sync.models import AccountData, InvestmentData, ItemData

JsonObject = dict[str, Any]
CONSENT_WARNING_DAYS = 30


def format_brl(value: float) -> str:
    sign = "-" if value < 0 else ""
    integer_part, decimal_part = f"{abs(value):,.2f}".split(".")
    return f"{sign}R$ {integer_part.replace(',', '.')},{decimal_part}"


def pluralize(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


def summarize(items: list[ItemData]) -> str:
    accounts = [data for item in items for data in item.accounts]
    investments = [data for item in items for data in item.investments]
    card_count = sum(1 for data in accounts if data.account.get("type") == "CREDIT")
    invested_total = sum(data.investment.get("balance") or 0 for data in investments)
    transaction_count = sum(len(data.transactions) for data in accounts)
    loan_count = sum(len(item.loans) for item in items)
    return ", ".join(
        [
            pluralize(len(accounts) - card_count, "conta", "contas"),
            pluralize(card_count, "cartão", "cartões"),
            f"{pluralize(len(investments), 'investimento', 'investimentos')} ({format_brl(invested_total)})",
            pluralize(loan_count, "empréstimo", "empréstimos"),
            pluralize(transaction_count, "transação", "transações"),
        ]
    )


def render_report(date_from: date, date_to: date, items: list[ItemData]) -> str:
    lines = [f"# Export Pluggy · {date_from.isoformat()} a {date_to.isoformat()}", "", f"> {summarize(items)}", ""]
    for item in items:
        lines.extend(render_item(item, date_to))
    return "\n".join(lines)


def render_item(item_data: ItemData, reference_day: date) -> list[str]:
    lines = [f"## {item_title(item_data)}", render_consent(item_data.item, reference_day), ""]
    for account_data in item_data.accounts:
        lines.extend(render_account(account_data))
    if item_data.investments:
        lines.extend(render_investments(item_data.investments))
    if item_data.loans:
        lines.extend(render_loans(item_data.loans))
    return lines


def item_title(item_data: ItemData) -> str:
    bank_accounts = [data for data in item_data.accounts if data.account.get("type") == "BANK"]
    named = bank_accounts or item_data.accounts
    if named:
        return named[0].account.get("name", "Banco")
    return item_data.item.get("id", "Banco")


def render_consent(item: JsonObject, reference_day: date) -> str:
    expires_at = item.get("consentExpiresAt")
    if not expires_at:
        return "- Consentimento Open Finance: sem data"
    expiry_day = date.fromisoformat(expires_at[:10])
    warning = " (**renovar**)" if expiry_day - reference_day <= timedelta(days=CONSENT_WARNING_DAYS) else ""
    return f"- Consentimento Open Finance até: {expiry_day.isoformat()}{warning}"


def render_account(account_data: AccountData) -> list[str]:
    account = account_data.account
    lines = [
        f"### {account.get('name', 'Conta')} ({account.get('type', '?')} / {account.get('subtype', '?')})",
        f"- Saldo: {format_brl(account.get('balance') or 0)}",
    ]
    credit_data = account.get("creditData")
    if credit_data:
        lines.append(f"- Limite disponível: {format_brl(credit_data.get('availableCreditLimit') or 0)}")
        lines.append(
            f"- Fechamento: {to_day(credit_data.get('balanceCloseDate'))} · Vencimento: {to_day(credit_data.get('balanceDueDate'))}"
        )
    lines.extend(["", "#### Transações"])
    lines.extend(render_transactions(account_data.transactions))
    if account_data.bills:
        lines.extend(["", "#### Faturas"])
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
                amount=format_brl(amount_in_account_currency(transaction) or 0),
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


def render_investments(investments: list[InvestmentData]) -> list[str]:
    funded = [data for data in investments if (data.investment.get("balance") or 0) > 0]
    empty_count = len(investments) - len(funded)
    lines = ["### Investimentos"]
    if funded:
        lines.extend(["| Nome | Tipo | Saldo líquido | Taxa | Status |", "|---|---|---|---|---|"])
        for data in funded:
            investment = data.investment
            lines.append(
                f"| {escape_cell(investment.get('name', '-'))} | {investment.get('type', '?')} / {investment.get('subtype', '?')} "
                f"| {format_brl(investment.get('balance') or 0)} | {format_rate(investment)} | {investment.get('status') or '-'} |"
            )
    if empty_count:
        lines.append(f"{pluralize(empty_count, 'investimento zerado', 'investimentos zerados')} (omitido{'s' if empty_count > 1 else ''}).")
    lines.extend(render_investment_movements(investments))
    lines.append("")
    return lines


def render_investment_movements(investments: list[InvestmentData]) -> list[str]:
    movements = [(data.investment, movement) for data in investments for movement in data.transactions]
    if not movements:
        return []
    rows = ["", "#### Movimentações no período", "| Data | Investimento | Tipo | Movimento | Valor |", "|---|---|---|---|---|"]
    for investment, movement in sorted(movements, key=lambda pair: pair[1].get("date", "")):
        rows.append(
            f"| {to_day(movement.get('date'))} | {escape_cell(investment.get('name', '-'))} | {movement.get('type', '-')} "
            f"| {movement.get('movementType', '-')} | {format_brl(movement.get('amount') or 0)} |"
        )
    return rows


def render_loans(loans: list[JsonObject]) -> list[str]:
    lines = ["### Empréstimos", "| Produto | Contratado | Parcelas pagas | Saldo devedor |", "|---|---|---|---|"]
    for loan in loans:
        installments = loan.get("installments") or {}
        payments = loan.get("payments") or {}
        lines.append(
            f"| {escape_cell(loan.get('productName', '-'))} | {format_brl(loan.get('contractAmount') or 0)} "
            f"| {installments.get('paidInstallments', '?')}/{installments.get('totalNumberOfInstallments', '?')} "
            f"| {format_brl(payments.get('contractOutstandingBalance') or 0)} |"
        )
    lines.append("")
    return lines


def format_rate(investment: JsonObject) -> str:
    rate = investment.get("rate")
    rate_type = investment.get("rateType")
    if rate is None:
        return "-"
    return f"{rate:g}% {rate_type}" if rate_type else f"{rate:g}%"


def to_day(iso_datetime: str | None) -> str:
    return iso_datetime[:10] if iso_datetime else "-"


def escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
