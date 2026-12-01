import argparse
import json
import os
import sys
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from financas_sync.categorize import (
    Categorizer,
    Review,
    Rule,
    append_review,
    append_rule,
    load_category_config,
    load_reviews,
    preview_rule,
)
from financas_sync.config import ConfigError, load_config, resolve_config_dir, secret_expiry
from financas_sync.confirmations import CANCELLED, DONE, Confirmation, append_confirmation, load_confirmations
from financas_sync.domain import Account, BankItem, Bill, Investment, Transaction, money
from financas_sync.health import Health, check_health
from financas_sync.installments import inference_warning, inferred_installments, with_inferred_installments
from financas_sync.markdown import MarkdownError, replace_generated_block
from financas_sync.monthly import month_markdown, month_report, month_title
from financas_sync.plan_markdown import plan_markdown
from financas_sync.reconciliation import bill_warnings, check_last_closed_bills, with_bill_months
from financas_sync.painel import PainelBuilder, month_cycle, next_month_cycle
from financas_sync.planning import Planning, load_planning
from financas_sync.pluggy_client import PluggyClient, PluggyError
from financas_sync.cashflow import cash_flow
from financas_sync.forecast import bill_forecasts
from financas_sync.projection import project
from financas_sync.render import (
    dump_json,
    print_rich,
    render_bill_forecasts,
    render_cards,
    render_cash_flow,
    render_painel,
    render_projection,
    render_reserve,
    render_rule_preview,
    render_simulation,
    render_status,
    render_warnings,
)
from financas_sync.reserve import ReserveStatus, reserve_status
from financas_sync.simulation import Scenario, SimulationError, simulate
from financas_sync.report import render_report, summarize
from financas_sync.store import Store
from financas_sync.sync import BANK_DATA_KEY, collect, ingest, sync_window
from financas_sync.validation import validate_categories

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
DATABASE_PATH = DATA_DIR / "financas.db"
ENV_FILE = PROJECT_ROOT / ".env"
CONFIG_DIR = resolve_config_dir(ENV_FILE, os.environ, default=PROJECT_ROOT)
PLANNING_PATH = CONFIG_DIR / "planejamento.toml"
CATEGORIES_PATH = CONFIG_DIR / "categorias.toml"
REVIEWS_PATH = CONFIG_DIR / "revisoes.toml"
# Month notes live next to the config folder (the vault's finance folder); without a config dir, in data/.
NOTES_DIR = CONFIG_DIR.parent if CONFIG_DIR != PROJECT_ROOT else DATA_DIR
LAST_SYNC_KEY = "last_sync"
SYNCED_AT_KEY = "synced_at"


class UsageError(RuntimeError):
    pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="financas", description="Finanças pessoais a partir do Open Finance (Meu Pluggy)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sync", help="Puxa do Pluggy e grava no banco local")
    status = commands.add_parser("status", help="Saúde das conexões: status, dados, consentimento e Client Secret")
    status.add_argument("--json", action="store_true", help="Saída em JSON")
    for name, help_text in (("painel", "Quanto ainda dá pra gastar no mês"), ("faturas", "Faturas dos cartões")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--json", action="store_true", help="Saída em JSON")
        command.add_argument("--hoje", type=date.fromisoformat, default=None, help="Simula outra data (YYYY-MM-DD)")
    projection = commands.add_parser("projecao", help="Mês a mês: livre, limites, folga e acumulado")
    projection.add_argument("--meses", type=int, default=12, help="Quantos meses depois do atual (padrão: 12)")
    projection.add_argument("--json", action="store_true", help="Saída em JSON")
    projection.add_argument("--detalhe", action="store_true", help="Abre as saídas em fixas, planejado, legado e reserva")
    projection.add_argument("--hoje", type=date.fromisoformat, default=None, help="Simula outra data (YYYY-MM-DD)")
    flow = commands.add_parser("fluxo", help="Saldo dia a dia com o dia mais apertado")
    flow.add_argument("--ate", type=date.fromisoformat, default=None, help="Até quando (padrão: fim do mês seguinte)")
    flow.add_argument("--json", action="store_true", help="Saída em JSON")
    flow.add_argument("--hoje", type=date.fromisoformat, default=None, help="Simula outra data (YYYY-MM-DD)")
    simulation = commands.add_parser("simular", help="E se eu comprar, assinar ou receber algo? Não grava nada")
    simulation.add_argument("nome")
    simulation.add_argument("valor", type=Decimal, help="Valor total (ou por mês, com --mensal)")
    simulation.add_argument("--data", type=date.fromisoformat, default=None, help="Quando (padrão: hoje)")
    simulation.add_argument("--parcelas", type=int, default=1, help="Parcelado no cartão")
    simulation.add_argument("--cartao", default=None, help="Apelido do cartão (padrão: o primeiro em uso)")
    simulation.add_argument("--mensal", action="store_true", help="Repete todo mês")
    simulation.add_argument("--ate", default=None, help="Último mês do --mensal (YYYY-MM)")
    simulation.add_argument("--entrada", action="store_true", help="É dinheiro entrando")
    simulation.add_argument("--meses", type=int, default=12)
    simulation.add_argument("--json", action="store_true", help="Saída em JSON")
    month = commands.add_parser("mes", help="Resumo do mês em Markdown (com --gravar, vai pra nota do mês no vault)")
    month.add_argument("mes", nargs="?", default=None, help="YYYY-MM (padrão: o mês atual)")
    month.add_argument("--gravar", action="store_true", help="Grava entre os marcadores da nota YYYY-MM.md")
    month.add_argument("--json", action="store_true", help="Saída em JSON")
    plan = commands.add_parser("plano", help="O planejamento.toml em Markdown (com --gravar, vai pro visao-geral.md)")
    plan.add_argument("--gravar", action="store_true", help="Grava entre os marcadores da nota")
    plan.add_argument("--nota", default="visao-geral.md", help="Nota de destino (padrão: visao-geral.md)")
    review = commands.add_parser("revisar", help="Categoriza uma transação da lista 'a revisar'")
    review.add_argument("chave")
    review.add_argument("categoria")
    review.add_argument("--nota", default=None)
    rule = commands.add_parser("regra", help="Cria uma regra de categoria, mostrando antes o que ela pega")
    rule.add_argument("padrao", help="Regex na descrição e no nome de quem paga ou recebe")
    rule.add_argument("categoria")
    rule.add_argument("--tipo", choices=["entrada", "saida"], default=None)
    rule.add_argument("--conta", default=None, help="Apelido da conta")
    rule.add_argument("--valor", type=Decimal, default=None, help="Valor exato")
    rule.add_argument("--testar", action="store_true", help="Só mostra o que pegaria, sem gravar")
    rule.add_argument("--primeiro", action="store_true", help="Grava antes das outras regras, pra ela vencer")
    confirm = commands.add_parser("confirmar", help="Marca um item planejado do mês como feito (ou cancelado)")
    confirm.add_argument("item", help="Nome do item, como no planejamento.toml")
    confirm.add_argument("mes", help="Mês do item (YYYY-MM)")
    confirm.add_argument("--cancelar", action="store_true", help="O item não vai acontecer")
    export = commands.add_parser("export", help="Relatório bruto em Markdown e JSON (formato antigo)")
    today = date.today()
    export.add_argument("--de", dest="date_from", type=date.fromisoformat, default=today.replace(day=1))
    export.add_argument("--ate", dest="date_to", type=date.fromisoformat, default=today)
    return parser


def pluggy_client() -> tuple[PluggyClient, list[str]]:
    config = load_config(ENV_FILE, os.environ)
    return PluggyClient(config.client_id, config.client_secret), config.item_ids


def open_store() -> Store:
    DATA_DIR.mkdir(exist_ok=True)
    return Store(DATABASE_PATH)


def require_file(path: Path) -> Path:
    if not path.exists():
        raise UsageError(f"Falta {path}. Copie {path.name}.example e preencha.")
    return path


def run_sync() -> None:
    client, item_ids = pluggy_client()
    store = open_store()
    try:
        last_sync = store.get_meta(LAST_SYNC_KEY)
        date_from, date_to = sync_window(date.today(), date.fromisoformat(last_sync) if last_sync else None)
        count = ingest(store, collect(client, item_ids, date_from, date_to), date_from, date_to)
        store.set_meta(LAST_SYNC_KEY, date_to.isoformat())
        store.set_meta(SYNCED_AT_KEY, datetime.now().isoformat(timespec="minutes"))
    finally:
        store.close()
    print(f"Sync de {date_from.isoformat()} a {date_to.isoformat()}: {count} transações gravadas em {DATABASE_PATH}")


@dataclass(frozen=True)
class Inputs:
    accounts: list[Account]
    transactions: list[Transaction]
    bills: list[Bill]
    planning: Planning
    categorizer: Categorizer
    confirmations: list[Confirmation]
    synced_at: datetime | None
    items: list[BankItem]
    investments: list[Investment]

    def builder(self, today: date, planning: Planning | None = None) -> PainelBuilder:
        plan = with_inferred_installments(planning or self.planning, self.accounts, self.transactions, self.bills, today)
        return PainelBuilder(
            self.accounts,
            self.transactions,
            self.bills,
            plan,
            self.categorizer,
            today,
            self.confirmations,
        )


def load_inputs() -> Inputs:
    store = open_store()
    try:
        accounts, transactions, bills = store.accounts(), store.transactions(), store.bills()
        synced_at = store.get_meta(BANK_DATA_KEY) or store.get_meta(SYNCED_AT_KEY)
        items, investments = store.items(), store.investments()
    finally:
        store.close()
    if not accounts:
        raise UsageError("Banco local vazio: rode `financas sync` primeiro.")
    transactions = with_bill_months(transactions, bills)
    categorizer = Categorizer(
        load_category_config(require_file(CATEGORIES_PATH)), load_reviews(REVIEWS_PATH), transactions
    )
    return Inputs(
        accounts,
        transactions,
        bills,
        load_planning(require_file(PLANNING_PATH)),
        categorizer,
        load_confirmations(REVIEWS_PATH),
        datetime.fromisoformat(synced_at) if synced_at else None,
        items,
        investments,
    )


def current_health(inputs: Inputs) -> Health:
    health = check_health(
        inputs.items,
        inputs.accounts,
        lambda account: inputs.planning.nickname(account.name, account.number),
        datetime.now(),
        secret_expiry(ENV_FILE, os.environ),
    )
    inferred = inferred_installments(inputs.planning, inputs.accounts, inputs.transactions, inputs.bills, date.today())
    warning = inference_warning(inferred)
    checks = check_last_closed_bills(
        inputs.accounts, inputs.bills, inputs.transactions, lambda account: inputs.planning.nickname(account.name, account.number)
    )
    extra = [*bill_warnings(checks), *([warning] if warning else [])]
    return replace(health, warnings=(*health.warnings, *extra)) if extra else health


def run_status(as_json: bool) -> None:
    health = current_health(load_inputs())
    if as_json:
        print(dump_json(health))
        return
    print_rich(render_status(health))


def default_until(today: date) -> date:
    return next_month_cycle(month_cycle(today)).end


def run_cash_flow(until: date | None, as_json: bool, today: date | None) -> None:
    start = today or date.today()
    result = cash_flow(load_inputs().builder(start), until or default_until(start))
    if as_json:
        print(dump_json(result))
        return
    print_rich(render_cash_flow(result))


def run_simulation(args: argparse.Namespace) -> None:
    inputs = load_inputs()
    today = date.today()
    scenario = Scenario(
        name=args.nome,
        amount=args.valor,
        on=args.data or today,
        installments=args.parcelas,
        card=args.cartao,
        monthly=args.mensal,
        until=args.ate,
        income=args.entrada,
    )
    try:
        result = simulate(lambda planning: inputs.builder(today, planning), inputs.planning, scenario, args.meses)
    except SimulationError as error:
        raise UsageError(str(error)) from error
    if args.json:
        print(dump_json(result))
        return
    print_rich(render_simulation(result))


def run_projection(months: int, as_json: bool, today: date | None, detailed: bool) -> None:
    result = project(load_inputs().builder(today or date.today()), months)
    if as_json:
        print(dump_json(result))
        return
    print_rich(render_projection(result, detailed))


def run_painel(as_json: bool, today: date | None) -> None:
    inputs = load_inputs()
    builder = inputs.builder(today or date.today())
    painel, synced_at = builder.build(), inputs.synced_at
    warnings = current_health(inputs).warnings
    reserve = current_reserve(inputs, builder)
    forecasts = bill_forecasts(builder, default_until(builder.today))
    if as_json:
        print(dump_json({"synced_at": synced_at, "alertas": warnings, "reserva": reserve, "painel": painel, "faturas": forecasts}))
        return
    if warnings:
        print_rich(render_warnings(warnings))
    print_rich(render_painel(painel, synced_at, datetime.now(), forecasts))
    print_rich(render_reserve(reserve))


def current_reserve(inputs: Inputs, builder: PainelBuilder) -> ReserveStatus:
    cycle = month_cycle(builder.today)
    return reserve_status(inputs.investments, inputs.planning, builder.reserve_applied(cycle), cycle.label)


def run_faturas(as_json: bool, today: date | None) -> None:
    builder = load_inputs().builder(today or date.today())
    cards = builder.card_statuses()
    forecasts = bill_forecasts(builder, default_until(builder.today))
    if as_json:
        print(dump_json({"cartoes": cards, "previsao": forecasts}))
        return
    print_rich(render_cards(cards))
    print_rich(render_bill_forecasts(forecasts))


def run_review(key: str, category: str, note: str | None) -> None:
    store = open_store()
    try:
        matches = [tx for tx in store.transactions() if tx.key == key]
    finally:
        store.close()
    if not matches:
        raise UsageError(f"Nenhuma transação com a chave {key}.")
    match = matches[0]
    review = Review(
        key, category, note, account_id=match.account_id, on=match.date, amount=match.amount, description=match.description
    )
    append_review(REVIEWS_PATH, review)
    print(f"{match.date.isoformat()} {match.description}: {category}" + (f" ({note})" if note else ""))


def run_rule(args: argparse.Namespace) -> None:
    entry: dict[str, object] = {"padrao": args.padrao, "categoria": args.categoria}
    optional = {"tipo": args.tipo, "conta": args.conta, "valor": float(args.valor) if args.valor is not None else None}
    entry.update({key: value for key, value in optional.items() if value is not None})
    validate_categories({"regra": [entry]})
    new_rule = Rule(args.padrao, args.categoria, money(args.valor) if args.valor is not None else None, args.tipo, args.conta)
    inputs = load_inputs()
    accounts = {account.id: account for account in inputs.accounts}

    def nickname(transaction: Transaction) -> str:
        account = accounts[transaction.account_id]
        return inputs.planning.nickname(account.name, account.number)

    recent_first = sorted(inputs.transactions, key=lambda transaction: transaction.date, reverse=True)
    config = load_category_config(require_file(CATEGORIES_PATH))
    def is_card(transaction: Transaction) -> bool:
        return accounts[transaction.account_id].is_card

    preview = preview_rule(config, new_rule, recent_first, nickname, is_card, first=args.primeiro)
    save = not args.testar and bool(preview.matches)
    if save:
        append_rule(CATEGORIES_PATH, new_rule, first=args.primeiro)
    print_rich(render_rule_preview(new_rule, preview, nickname, saved=save))
    if not args.testar and not preview.matches:
        raise UsageError("A regra não pega nada no histórico, então não gravei. Confira o padrão com --testar.")


def run_month(label: str | None, save: bool, as_json: bool) -> None:
    today = date.today()
    label = label or today.strftime("%Y-%m")
    try:
        cycle = month_cycle(date.fromisoformat(f"{label}-01"))
    except ValueError as error:
        raise UsageError(f"Mês inválido: {label} (use YYYY-MM).") from error
    if cycle.start > today:
        raise UsageError(f"{label} ainda não começou: use `financas projecao` pra meses futuros.")
    inputs = load_inputs()
    report = month_report(inputs.builder(min(today, cycle.end)), label)
    if as_json:
        print(dump_json(report))
        return
    text = month_markdown(report, datetime.now(), inputs.synced_at)
    if not save:
        print(text)
        return
    path = NOTES_DIR / f"{label}.md"
    try:
        replace_generated_block(path, text, title=month_title(label))
    except MarkdownError as error:
        raise UsageError(str(error)) from error
    print(f"Resumo de {label} gravado em {path}")


def run_plan(save: bool, note: str) -> None:
    text = plan_markdown(load_planning(require_file(PLANNING_PATH)), date.today())
    if not save:
        print(text)
        return
    path = NOTES_DIR / note
    try:
        replace_generated_block(path, text, title="Finanças · Visão geral")
    except MarkdownError as error:
        raise UsageError(str(error)) from error
    print(f"Plano gravado em {path}")


def run_confirm(item: str, month: str, cancel: bool) -> None:
    try:
        date.fromisoformat(f"{month}-01")
    except ValueError as error:
        raise UsageError(f"Mês inválido: {month} (use YYYY-MM).") from error
    name = load_planning(require_file(PLANNING_PATH)).item_name(item)
    if name is None:
        raise UsageError(f"Nenhum item chamado {item!r} no planejamento.toml.")
    confirmation = Confirmation(name, month, CANCELLED if cancel else DONE)
    append_confirmation(REVIEWS_PATH, confirmation)
    print(f"{name} ({month}): {confirmation.state}")


def run_export(date_from: date, date_to: date) -> None:
    client, item_ids = pluggy_client()
    items = collect(client, item_ids, date_from, date_to)
    DATA_DIR.mkdir(exist_ok=True)
    base_name = f"export-{date_from.isoformat()}_{date_to.isoformat()}"
    (DATA_DIR / f"{base_name}.json").write_text(
        json.dumps([asdict(item) for item in items], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    report_path = DATA_DIR / f"{base_name}.md"
    report_path.write_text(render_report(date_from, date_to, items), encoding="utf-8")
    print(f"{summarize(items)}. Relatório: {report_path}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.command == "sync":
            run_sync()
        elif args.command == "status":
            run_status(args.json)
        elif args.command == "painel":
            run_painel(args.json, args.hoje)
        elif args.command == "faturas":
            run_faturas(args.json, args.hoje)
        elif args.command == "revisar":
            run_review(args.chave, args.categoria, args.nota)
        elif args.command == "fluxo":
            run_cash_flow(args.ate, args.json, args.hoje)
        elif args.command == "simular":
            run_simulation(args)
        elif args.command == "projecao":
            run_projection(args.meses, args.json, args.hoje, args.detalhe)
        elif args.command == "mes":
            run_month(args.mes, args.gravar, args.json)
        elif args.command == "plano":
            run_plan(args.gravar, args.nota)
        elif args.command == "regra":
            run_rule(args)
        elif args.command == "confirmar":
            run_confirm(args.item, args.mes, args.cancelar)
        else:
            run_export(args.date_from, args.date_to)
    except (ConfigError, PluggyError, UsageError) as error:
        print(f"Erro: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
