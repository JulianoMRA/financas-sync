import dataclasses
import json
from collections.abc import Callable, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from rich.console import Console, Group
from rich.panel import Panel as RichPanel
from rich.table import Table
from rich.text import Text

from financas_sync.bills import CardStatus
from financas_sync.cashflow import CashFlow
from financas_sync.categorize import Rule, RulePreview
from financas_sync.domain import Transaction, month_label
from financas_sync.forecast import CONFIRMED, EXPECTED, BillForecast
from financas_sync.health import Health
from financas_sync.painel import AgendaItem, Painel, ReviewItem
from financas_sync.planning import INCOME
from financas_sync.projection import Projection
from financas_sync.report import format_brl
from financas_sync.reserve import ReserveStatus
from financas_sync.simulation import Scenario, Simulation

BAR_WIDTH = 20
STALE_HOURS = 24


def short_date(day: date) -> str:
    return day.strftime("%d/%m")


def money_text(value: Decimal, positive_style: str = "green") -> Text:
    return Text(format_brl(float(value)), style=positive_style if value >= 0 else "red")


def usage_bar(spent: Decimal, limit: Decimal) -> Text:
    ratio = float(spent / limit) if limit > 0 else 1.0
    filled = min(round(ratio * BAR_WIDTH), BAR_WIDTH)
    style = "green" if ratio < 0.8 else "yellow" if ratio <= 1 else "red"
    return Text("█" * filled, style=style) + Text("░" * (BAR_WIDTH - filled), style="dim")


def freshness(synced_at: datetime | None, now: datetime) -> Text:
    if synced_at is None:
        return Text("sem sync: rode `financas sync`", style="red")
    hours = (now - synced_at).total_seconds() / 3600
    label = f"dados de {synced_at.strftime('%d/%m %H:%M')}"
    return Text(label + (" (desatualizado)" if hours > STALE_HOURS else ""), style="yellow" if hours > STALE_HOURS else "dim")


def render_painel(
    painel: Painel, synced_at: datetime | None, now: datetime, forecasts: Sequence[BillForecast] = ()
) -> Group:
    cycle = painel.cycle
    title = (
        f"{month_label(cycle.label)} · {short_date(cycle.start)} a {short_date(cycle.end)}"
        f" · faltam {cycle.days_left(painel.today)} dias"
    )
    if painel.can_spend >= 0:
        headline = Text.assemble(
            (f"Pode gastar até {short_date(cycle.end)}: ", "bold"),
            money_text(painel.can_spend),
            (f"   ({format_brl(float(painel.per_day))} por dia)", "dim"),
        )
    else:
        headline = Text.assemble(
            ("Sem margem: faltam ", "bold red"),
            money_text(-painel.can_spend, positive_style="bold red"),
            (" pra fechar as contas previstas", "bold red"),
        )
    parts: list[Any] = [RichPanel(headline, title=title, subtitle=freshness(synced_at, now), border_style="cyan")]
    parts.append(render_math(painel))
    if painel.agenda:
        parts.append(render_agenda(painel))
    if forecasts:
        parts.append(render_bill_forecasts(forecasts))
    parts.append(render_categories(painel))
    if painel.reviews:
        parts.append(render_reviews(painel))
    if painel.orphan_reviews:
        parts.append(render_orphan_reviews(painel))
    return Group(*parts)


def render_math(painel: Painel) -> Table:
    table = Table(title="Como chegamos aqui", show_header=False, box=None, padding=(0, 2))
    table.add_column(style="bold")
    table.add_column(justify="right")
    table.add_row("Saldo em conta", money_text(painel.balance))
    table.add_row("+ Entradas que faltam no mês", money_text(painel.pending_income))
    table.add_row("- Saídas que faltam no mês", money_text(-painel.pending_outflows))
    table.add_row("- Cartões (Nubank inteiro, Inter só a fatura que fecha no mês)", money_text(-painel.card_debt))
    table.add_row("- Reserva do mês", money_text(-painel.pending_reserve))
    table.add_row("= Livre no caixa", money_text(painel.cash_free))
    if painel.limits_free is not None:
        table.add_row("Limites que restam", money_text(painel.limits_free))
    upcoming = painel.next_cycle
    table.add_row(
        f"Fim de {month_label(upcoming.label)}, sem gasto novo",
        money_text(upcoming.starting_free),
    )
    if upcoming.budget > 0:
        table.add_row(f"- Limites de {month_label(upcoming.label)}", money_text(-upcoming.budget))
    table.add_row(
        Text("Pode gastar = o menor entre o livre no caixa, os limites e o que sobra no mês seguinte", style="yellow"),
        money_text(painel.can_spend),
    )
    return table


def agenda_situation(item: AgendaItem) -> str:
    return CONFIRMED if item.kind == "fatura" else EXPECTED


def render_agenda(painel: Painel) -> Table:
    table = Table(title="O que ainda vai acontecer", title_justify="left")
    table.add_column("Data")
    table.add_column("Item")
    table.add_column("Situação")
    table.add_column("Valor", justify="right")
    for item in painel.agenda:
        label = f"{item.name}, no {item.card}" if item.card else item.name
        name = Text(f"{label} (não identificado)", style="yellow") if item.late else Text(label)
        table.add_row(short_date(item.on), name, agenda_situation(item), money_text(item.amount))
    if any(item.late for item in painel.agenda):
        table.caption = 'Não identificado: passou da data e não apareceu no extrato. Entrada atrasada não conta no caixa. Resolva com `financas confirmar "<item>" <YYYY-MM>` (ou --cancelar).'
    return table


def render_categories(painel: Painel) -> Table:
    table = Table(title="Gasto do mês por categoria", title_justify="left")
    table.add_column("Categoria")
    if painel.limits:
        table.add_column("Uso")
        table.add_column("Gasto / limite", justify="right")
        table.add_column("Resta", justify="right")
        for usage in painel.limits:
            table.add_row(
                usage.name,
                usage_bar(usage.spent, usage.limit),
                f"{format_brl(float(usage.spent))} / {format_brl(float(usage.limit))}",
                money_text(usage.remaining),
            )
        return table
    table.add_column("Gasto", justify="right")
    for name, amount in painel.spending:
        table.add_row(name, format_brl(float(amount)))
    if not painel.spending:
        table.add_row(Text("Nenhum gasto variável ainda", style="dim"), "")
    table.caption = "Sem limites neste mês."
    return table


def review_table(title: str, reviews: list[ReviewItem], caption: str) -> Table:
    table = Table(title=f"{title} ({len(reviews)})", title_justify="left", caption=caption)
    table.add_column("Chave", style="cyan")
    table.add_column("Data")
    table.add_column("Conta")
    table.add_column("Descrição", overflow="fold")
    table.add_column("Valor", justify="right")
    for review in reviews:
        table.add_row(review.key, short_date(review.on), review.account, review.description, money_text(-review.amount))
    return table


def render_reviews(painel: Painel) -> Group:
    spending = [review for review in painel.reviews if review.direction != INCOME]
    income = [review for review in painel.reviews if review.direction == INCOME]
    parts: list[Any] = []
    if spending:
        parts.append(review_table("A revisar: gastos", spending, 'Categorizar: financas revisar <chave> <categoria> --nota "..."'))
    if income:
        caption = (
            "Já estão no saldo. Reembolso (alguém pagou a parte dela): revise com a categoria do gasto, que ele abate. "
            "Presente ou extra: revise como Ignorar."
        )
        parts.append(review_table("Entradas não planejadas", income, caption))
    return Group(*parts)


def render_cards(cards: list[CardStatus]) -> Table:
    table = Table(title="Faturas", title_justify="left")
    table.add_column("Cartão")
    table.add_column("Fatura fechada (mês do fechamento)")
    table.add_column("Próximas faturas")
    table.add_column("Limite disponível", justify="right")
    table.add_column("Dívida total", justify="right")
    for status in cards:
        closed = status.last_closed
        closed_month = month_label((closed.closing_date or closed.due_date).strftime("%Y-%m")) if closed else ""
        closed_text = (
            f"{closed_month} (vence {short_date(closed.due_date)}): falta {format_brl(float(closed.remaining))}"
            if closed and closed.remaining > 0
            else f"{closed_month}: paga" if closed else "-"
        )
        upcoming = "\n".join(
            f"{month_label(bill.month)} (vence {short_date(bill.due_date)}): {format_brl(float(bill.amount))}"
            for bill in status.open_bills
        )
        available = status.account.available_limit
        table.add_row(
            status.nickname + (" (legado)" if status.legacy else ""),
            closed_text,
            upcoming or "-",
            format_brl(float(available)) if available is not None else "-",
            money_text(-status.total_debt),
        )
    return table


def render_bill_forecasts(forecasts: Sequence[BillForecast]) -> Table:
    table = Table(
        title="Faturas: confirmado e esperado (R$)",
        title_justify="left",
        caption="Confirmado: já lançado no cartão. Esperado: itens do plano que caem na fatura e ainda não apareceram no extrato.",
    )
    for column, justify in (("Fatura", "left"), ("Vence", "left"), ("Confirmado", "right"), ("Esperado", "right"), ("Total", "right")):
        table.add_column(column, justify=justify)
    for forecast in forecasts:
        table.add_row(
            forecast.label,
            short_date(forecast.due_date),
            amount_cell(forecast.confirmed),
            amount_cell(forecast.expected_total),
            amount_cell(forecast.total),
            style="bold",
        )
        for charge in forecast.expected:
            table.add_row(f"  + {charge.name} ({short_date(charge.on)})", "", "", amount_cell(charge.amount), "", style="dim")
    return table


def print_rich(renderable: Any) -> None:
    Console().print(renderable)


def to_jsonable(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        result = {field.name: to_jsonable(getattr(value, field.name)) for field in dataclasses.fields(value)}
        for name in ("remaining", "total_debt", "free", "slack", "lowest", "gap", "label", "expected_total", "total", "situation"):
            if hasattr(value, name) and name not in result:
                result[name] = to_jsonable(getattr(value, name))
        return result
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(item) for item in value]
    return value


def dump_json(value: Any) -> str:
    return json.dumps(to_jsonable(value), ensure_ascii=False, indent=2)


def render_orphan_reviews(painel: Painel) -> Text:
    lines = [f"Revisões que perderam a transação ({len(painel.orphan_reviews)}): confira e revise de novo"]
    for review in painel.orphan_reviews:
        day = short_date(review.on) if review.on else "--/--"
        amount = format_brl(float(abs(review.amount))) if review.amount is not None else ""
        lines.append(f"  {day} {review.description or review.key} {amount} -> {review.category}")
    return Text("\n".join(lines), style="yellow")


def amount_cell(value: Decimal) -> Text:
    return Text(format_brl(float(value)).replace("R$ ", ""), style="red" if value < 0 else "")


def render_projection(projection: Projection, detailed: bool = False) -> Group:
    caption = (
        "Saídas = fixas + planejado + fatura do cartão legado (no mês em que fecha) + reserva. "
        "Folga = entradas - saídas - limites. Acumulado = soma das folgas, com os limites gastos."
    )
    table = Table(title=f"Projeção a partir do fim de {month_label(projection.current)} (R$)", title_justify="left", caption=caption)
    columns = ["Mês", "Entradas"]
    columns += ["Fixas", "Planejado", "Legado", "Reserva"] if detailed else ["Saídas"]
    columns += ["Limites", "Folga", "Acumulado"]
    for column in columns:
        table.add_column(column, justify="left" if column == "Mês" else "right")
    for row in projection.rows:
        outflows = [row.outflows, row.planned, row.bills, row.reserve] if detailed else [row.incomes - row.free]
        cells = [row.incomes, *(-value for value in outflows), -row.budget, row.slack, row.carry]
        table.add_row(month_label(row.label), *(amount_cell(value) for value in cells))
    start = Text.assemble((f"Sobra no fim de {month_label(projection.current)}: ", "bold"), money_text(projection.start))
    parts: list[Any] = [start, table]
    lowest = projection.lowest
    if lowest is not None:
        parts.append(
            Text.assemble(
                (f"Ponto mais baixo: {month_label(lowest.label)}, acumulado de ", "bold"), money_text(lowest.carry)
            )
        )
    return Group(*parts)


def bill_parts(forecast: BillForecast) -> list[tuple[str, str, Decimal]]:
    parts: list[tuple[str, str, Decimal]] = []
    if forecast.confirmed != 0:
        parts.append(("  já lançado no cartão", CONFIRMED, forecast.confirmed))
    parts.extend((f"  + {charge.name} ({short_date(charge.on)})", EXPECTED, charge.amount) for charge in forecast.expected)
    return parts


def render_cash_flow(flow: CashFlow) -> Group:
    table = Table(
        title=f"Saldo dia a dia até {short_date(flow.until)}/{flow.until.year} (R$)",
        title_justify="left",
        caption=(
            "Cartão sai no vencimento da fatura, numa linha só. Confirmado: já está no banco. Esperado: vem do plano. "
            "Conta só o previsto, sem o dia a dia coberto pelos limites."
        ),
    )
    for column, justify in (("Data", "left"), ("Item", "left"), ("Situação", "left"), ("Valor", "right"), ("Saldo", "right")):
        table.add_column(column, justify=justify)
    lowest = flow.lowest
    for event in flow.events:
        style = "bold" if event is lowest else ""
        table.add_row(
            short_date(event.on), event.name, event.situation, amount_cell(event.amount), amount_cell(event.balance), style=style
        )
        if event.bill is not None and event.bill.expected:
            for label, situation, amount in bill_parts(event.bill):
                table.add_row("", label, situation, amount_cell(-amount), "", style="dim")
    parts: list[Any] = [table]
    if lowest is not None:
        parts.append(
            Text.assemble((f"Dia mais apertado: {short_date(lowest.on)}, saldo de ", "bold"), money_text(lowest.balance))
        )
    return Group(*parts)


def scenario_label(scenario: Scenario) -> str:
    amount = format_brl(float(scenario.amount))
    if scenario.income:
        kind = "entrada mensal" if scenario.monthly else "entrada"
    elif scenario.monthly:
        kind = "por mês" + (f" até {month_label(scenario.until)}" if scenario.until else "")
    elif scenario.installments > 1:
        kind = f"em {scenario.installments}x" + (f" no {scenario.card}" if scenario.card else "")
    else:
        kind = "à vista"
    return f"E se: {scenario.name}, {amount} {kind}, a partir de {short_date(scenario.on)}/{scenario.on.year}"


def render_simulation(simulation: Simulation) -> Group:
    table = Table(title=scenario_label(simulation.scenario) + " (R$)", title_justify="left")
    for column in ("Mês", "Folga antes", "Folga depois", "Acumulado antes", "Acumulado depois"):
        table.add_column(column, justify="left" if column == "Mês" else "right")
    for row in simulation.rows:
        changed = row.before.slack != row.after.slack
        table.add_row(
            month_label(row.label),
            amount_cell(row.before.slack),
            amount_cell(row.after.slack),
            amount_cell(row.before.carry),
            amount_cell(row.after.carry),
            style="bold" if changed else "dim",
        )
    verdict = simulation_verdict(simulation)
    return Group(table, verdict) if verdict else Group(table)


def simulation_verdict(simulation: Simulation) -> Text | None:
    lowest = simulation.after.lowest
    if lowest is None:
        return None
    if lowest.carry >= 0:
        return Text.assemble(
            (f"Cabe: o menor acumulado fica em {month_label(lowest.label)}, com ", "bold"), money_text(lowest.carry)
        )
    # Only months the scenario pushes below zero (or deeper) count against it; the plan may already be negative.
    worse = next((row for row in simulation.rows if row.after.carry < 0 and row.after.carry < row.before.carry), None)
    if worse is None:
        first = next(row for row in simulation.after.rows if row.carry < 0)
        return Text(
            f"Não piora o plano, mas o acumulado já fica negativo em {month_label(first.label)} sem isso.", style="yellow"
        )
    return Text.assemble(
        (f"Não cabe: o acumulado fica negativo em {month_label(worse.label)} e chega a ", "bold red"),
        money_text(lowest.carry, positive_style="bold red"),
        (f" em {month_label(lowest.label)}", "bold red"),
    )


def render_warnings(warnings: tuple[str, ...]) -> Text:
    return Text("\n".join(f"Atenção: {warning}" for warning in warnings), style="bold yellow")


def render_status(health: Health) -> Group:
    table = Table(title="Conexões com os bancos", title_justify="left")
    for column in ("Banco", "Status", "Dados de", "Consentimento até"):
        table.add_column(column)
    for bank in health.banks:
        healthy = bank.status == "UPDATED"
        table.add_row(
            bank.name,
            Text(f"{bank.status} / {bank.execution_status}", style="green" if healthy else "red"),
            bank.data_at.strftime("%d/%m %H:%M") if bank.data_at else "-",
            bank.consent_expires_at.isoformat() if bank.consent_expires_at else "-",
        )
    secret = health.secret_expires_at.isoformat() if health.secret_expires_at else "não informado (PLUGGY_SECRET_EXPIRES_AT no .env)"
    parts: list[Any] = [table, Text(f"Client Secret do Pluggy vale até: {secret}")]
    parts.append(render_warnings(health.warnings) if health.warnings else Text("Tudo certo com as conexões.", style="green"))
    return Group(*parts)


def render_reserve(status: ReserveStatus) -> Text:
    parts: list[Any] = [("Reserva: ", "bold"), (f"{format_brl(float(status.balance))} investidos", "")]
    if status.planned_to_date > 0:
        parts.append((f" (plano até agora: {format_brl(float(status.planned_to_date))}", "dim"))
        if status.gap > 0:
            parts.append((f"; faltam {format_brl(float(status.gap))}", "yellow"))
        parts.append((")", "dim"))
    if status.planned_this_month > 0:
        applied = format_brl(float(status.applied_this_month))
        parts.append((f" · este mês {applied} de {format_brl(float(status.planned_this_month))}", ""))
    return Text.assemble(*parts)


def render_rule_preview(rule: Rule, preview: RulePreview, nickname: Callable[[Transaction], str], saved: bool) -> Group:
    count = len(preview.matches)
    noun = "transação" if count == 1 else "transações"
    title = f"Regra {rule.pattern} -> {rule.category} pega {count} {noun} do histórico"
    table = Table(title=title, title_justify="left")
    for column, justify in (("Data", "left"), ("Conta", "left"), ("Descrição", "left"), ("Valor", "right")):
        table.add_column(column, justify=justify)
    for transaction in preview.matches[:15]:
        table.add_row(short_date(transaction.date), nickname(transaction), transaction.searchable_text.strip(), amount_cell(transaction.amount))
    parts: list[Any] = [table]
    for pattern, shadowed in preview.shadowed.items():
        noun = "transação já bate" if shadowed == 1 else "transações já batem"
        parts.append(Text(f"{shadowed} {noun} na regra anterior {pattern}, que vence (a primeira que bater vale).", style="yellow"))
    parts.append(Text("Gravada no categorias.toml." if saved else "Só teste: nada foi gravado.", style="green" if saved else "dim"))
    return Group(*parts)
