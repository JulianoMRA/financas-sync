from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from financas_sync.categorize import IGNORE, REVIEW
from financas_sync.domain import month_label
from financas_sync.painel import (
    ZERO,
    AgendaItem,
    LimitUsage,
    PainelBuilder,
    matches_pattern,
    month_cycle,
    occurrences,
    signed,
)
from financas_sync.planning import INCOME
from financas_sync.report import format_brl

PAID = "pago"
BY_DATE = "pela data"
PENDING = "pendente"
NOT_IDENTIFIED = "não identificado"
CONFIRMED = "confirmado"


@dataclass(frozen=True)
class FixedLine:
    on: date
    name: str
    amount: Decimal
    state: str


@dataclass(frozen=True)
class IncomeLine:
    on: date
    description: str
    account: str
    amount: Decimal
    category: str | None


@dataclass(frozen=True)
class BillLine:
    card: str
    due: date
    amount: Decimal
    state: str


@dataclass(frozen=True)
class MonthReport:
    label: str
    as_of: date
    complete: bool
    fixed: tuple[FixedLine, ...] = field(default_factory=tuple)
    incomes: tuple[IncomeLine, ...] = field(default_factory=tuple)
    spending: tuple[tuple[str, Decimal], ...] = field(default_factory=tuple)
    limits: tuple[LimitUsage, ...] = field(default_factory=tuple)
    bills: tuple[BillLine, ...] = field(default_factory=tuple)
    spending_reviews: int = 0
    income_reviews: int = 0


def pending_state(item: AgendaItem | None) -> str | None:
    if item is None:
        return None
    return NOT_IDENTIFIED if item.late else PENDING


def fixed_lines(builder: PainelBuilder, label: str) -> list[FixedLine]:
    cycle = month_cycle(date.fromisoformat(f"{label}-01"))
    pending = {(item.name, item.on): item for item in builder.pending_agenda(cycle)}
    lines: list[FixedLine] = []
    for recurring in builder.recurring_items():
        for on in occurrences(recurring, cycle):
            state = CONFIRMED if builder.is_confirmed(recurring.name, on) else pending_state(pending.get((recurring.name, on)))
            lines.append(FixedLine(on, recurring.name, signed(recurring), state or (PAID if recurring.pattern else BY_DATE)))
    for planned in builder.planning.planned:
        if not cycle.start <= planned.on <= cycle.end:
            continue
        state = CONFIRMED if builder.is_confirmed(planned.name, planned.on) else pending_state(pending.get((planned.name, planned.on)))
        lines.append(FixedLine(planned.on, planned.name, -planned.amount, state or PAID))
    return sorted(lines, key=lambda line: (line.on, line.name))


def income_lines(builder: PainelBuilder, label: str) -> list[IncomeLine]:
    lines: list[IncomeLine] = []
    accounts = builder.accounts
    for transaction in builder.transactions:
        account = accounts[transaction.account_id]
        if account.is_card or transaction.amount <= 0 or transaction.date.strftime("%Y-%m") != label:
            continue
        if transaction.date > builder.today:
            continue
        planned = next((item for item in builder.recurring_items() if matches_pattern(item, transaction, is_card=False)), None)
        category = f"plano: {planned.name}" if planned else builder.categorize(transaction).category
        if category == IGNORE:
            continue
        description = display_text(transaction.description, transaction.counterpart)
        lines.append(IncomeLine(transaction.date, description, builder.nickname(account), transaction.amount, category))
    return lines


def display_text(description: str, counterpart: str | None) -> str:
    # Markdown tables break on pipes, and Nubank already puts the counterpart in the description.
    text = description if not counterpart or counterpart.lower() in description.lower() else f"{description} {counterpart}"
    return " · ".join(part.strip() for part in text.split("|") if part.strip())


def bill_lines(builder: PainelBuilder, label: str) -> list[BillLine]:
    accounts = builder.accounts
    lines = [
        BillLine(
            builder.nickname(accounts[bill.account_id]),
            bill.due_date,
            bill.total,
            "paga" if bill.remaining == ZERO else f"aberta (falta {format_brl(float(bill.remaining))})",
        )
        for bill in builder.bills
        if bill.due_date.strftime("%Y-%m") == label and bill.account_id in accounts
    ]
    for status in builder.card_statuses():
        for payable in status.payable():
            if not payable.closed and payable.due_date.strftime("%Y-%m") == label:
                lines.append(BillLine(status.nickname, payable.due_date, payable.amount, "aberta (prevista)"))
    return sorted(lines, key=lambda line: (line.due, line.card))


def month_report(builder: PainelBuilder, label: str) -> MonthReport:
    """The month seen from `builder.today`: what was paid, what came in, what was spent and what is still open."""
    cycle = month_cycle(date.fromisoformat(f"{label}-01"))
    spending, reviews = builder.spending_and_reviews(cycle)
    budget = builder.planning.budget_for(label)
    limits = (
        tuple(
            LimitUsage(group.name, group.amount, sum((spending.get(category, ZERO) for category in group.categories), ZERO))
            for group in budget.limits
        )
        if budget
        else ()
    )
    return MonthReport(
        label=label,
        as_of=builder.today,
        complete=builder.today >= cycle.end,
        fixed=tuple(fixed_lines(builder, label)),
        incomes=tuple(income_lines(builder, label)),
        spending=tuple(sorted(spending.items(), key=lambda pair: -pair[1])),
        limits=limits,
        bills=tuple(bill_lines(builder, label)),
        spending_reviews=sum(1 for review in reviews if review.direction != INCOME),
        income_reviews=sum(1 for review in reviews if review.direction == INCOME),
    )


def category_label(category: str | None) -> str:
    return "a revisar" if category is None or category == REVIEW else category


def brl(value: Decimal) -> str:
    return format_brl(float(value))


def month_markdown(report: MonthReport, generated_at: datetime, bank_data_at: datetime | None) -> str:
    period = "mês fechado" if report.complete else f"parcial, até {report.as_of.strftime('%d/%m')}"
    source = f" · dados do Pluggy de {bank_data_at.strftime('%d/%m %H:%M')}" if bank_data_at else ""
    lines = [
        "## Resumo do mês (gerado)",
        f"_Gerado em {generated_at.strftime('%d/%m %H:%M')}{source} · {period}. Fonte: `financas mes {report.label}`._",
        "",
        "### Fixos do mês",
        "| Data | Item | Valor | Situação |",
        "|---|---|---|---|",
        *(f"| {line.on.strftime('%d/%m')} | {line.name} | {brl(line.amount)} | {line.state} |" for line in report.fixed),
        "",
        "### Entradas que caíram",
    ]
    if report.incomes:
        lines += ["| Data | Descrição | Conta | Valor | Categoria |", "|---|---|---|---|---|"]
        lines += [
            f"| {line.on.strftime('%d/%m')} | {line.description} | {line.account} | {brl(line.amount)} | {category_label(line.category)} |"
            for line in report.incomes
        ]
    else:
        lines.append("Nenhuma até agora.")
    lines += ["", "### Gasto por categoria"]
    if report.limits:
        lines += ["| Limite | Gasto | Teto | Resta |", "|---|---|---|---|"]
        lines += [f"| {usage.name} | {brl(usage.spent)} | {brl(usage.limit)} | {brl(usage.remaining)} |" for usage in report.limits]
    elif report.spending:
        lines += ["| Categoria | Gasto |", "|---|---|"]
        lines += [f"| {category} | {brl(amount)} |" for category, amount in report.spending]
    else:
        lines.append("Nenhum gasto variável categorizado.")
    lines += ["", "### Faturas que vencem no mês"]
    if report.bills:
        lines += ["| Cartão | Vencimento | Valor | Situação |", "|---|---|---|---|"]
        lines += [f"| {line.card} | {line.due.strftime('%d/%m')} | {brl(line.amount)} | {line.state} |" for line in report.bills]
    else:
        lines.append("Nenhuma.")
    lines += [
        "",
        "### Pendências",
        f"- {report.spending_reviews} gastos a revisar e {report.income_reviews} entradas não planejadas (`financas painel`).",
    ]
    late = [line.name for line in report.fixed if line.state == NOT_IDENTIFIED]
    if late:
        lines.append(f"- Não identificados: {', '.join(late)} (`financas confirmar`).")
    return "\n".join(lines)


def month_title(label: str) -> str:
    return f"Finanças · {label} ({month_label(label)})"
