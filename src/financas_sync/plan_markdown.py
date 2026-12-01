from datetime import date
from decimal import Decimal

from financas_sync.domain import month_label
from financas_sync.planning import Planning, Recurring
from financas_sync.report import format_brl

ZERO = Decimal("0.00")


def brl(value: Decimal) -> str:
    return format_brl(float(value))


def validity(item: Recurring) -> str:
    if item.start and item.end:
        return f"de {month_label(item.start)} a {month_label(item.end)}"
    if item.start:
        return f"de {month_label(item.start)}"
    if item.end:
        return f"até {month_label(item.end)}"
    return "sempre"


def day_text(item: Recurring) -> str:
    return str(item.day) if item.day is not None else "-"


def table(header: list[str], rows: list[list[str]], empty: str = "Nenhum.") -> list[str]:
    if not rows:
        return [empty]
    return [f"| {' | '.join(header)} |", f"|{'---|' * len(header)}", *(f"| {' | '.join(row)} |" for row in rows)]


def plan_markdown(planning: Planning, today: date) -> str:
    """The plan as the vault shows it, generated from planejamento.toml so there is a single source."""
    month = today.strftime("%Y-%m")
    incomes = sum((item.amount for item in planning.incomes if item.active_in(month)), ZERO)
    fixed_out = sum((item.amount for item in [*planning.outflows, *planning.subscriptions] if item.active_in(month)), ZERO)
    lines = [
        "## Plano (gerado do planejamento.toml)",
        "_Fonte: `planejamento.toml`. Pra mudar, edite o TOML e rode `financas plano --gravar`._",
        "",
        f"- Entradas fixas em {month_label(month)}: {brl(incomes)}",
        f"- Saídas fixas + assinaturas em {month_label(month)}: {brl(fixed_out)}",
        "",
        "### Entradas fixas",
        *table(["Entrada", "Valor", "Dia", "Vigência"], [[i.name, brl(i.amount), day_text(i), validity(i)] for i in planning.incomes]),
        "",
        "### Saídas fixas",
        *table(["Saída", "Valor", "Dia", "Vigência"], [[i.name, brl(i.amount), day_text(i), validity(i)] for i in planning.outflows]),
        "",
        "### Assinaturas",
        *table(
            ["Assinatura", "Valor", "Cartão", "Dia", "Vigência"],
            [[i.name, brl(i.amount), i.card or "-", day_text(i), validity(i)] for i in planning.subscriptions],
        ),
        "",
        "### Cartões",
        *table(
            ["Cartão", "Fecha", "Vence", "Uso"],
            [[c.nickname, str(c.closing_day), str(c.due_day), "legado (parcelas fora dos limites)" if c.legacy else "em uso"] for c in planning.cards],
        ),
        "",
        "### Reserva (caixinha)",
        *table(["A partir de", "Por mês"], [[month_label(r.start), brl(r.amount)] for r in planning.reserves]),
    ]
    for budget in planning.budgets:
        lines += ["", f"### Limites a partir de {month_label(budget.start)}"]
        total = sum((group.amount for group in budget.limits), ZERO)
        rows = [[group.name, brl(group.amount)] for group in budget.limits] + [["**Total**", f"**{brl(total)}**"]]
        lines += table(["Limite", "Valor"], rows)
    upcoming = sorted((p for p in planning.planned if p.on >= today.replace(day=1)), key=lambda p: p.on)
    lines += [
        "",
        "### Gastos planejados",
        *table(
            ["Data", "Item", "Valor", "Cartão"],
            [[p.on.strftime("%d/%m/%Y"), p.name, brl(p.amount), p.card or "-"] for p in upcoming],
        ),
    ]
    return "\n".join(lines)
