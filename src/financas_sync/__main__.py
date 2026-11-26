import argparse
import json
import os
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

from financas_sync.config import ConfigError, load_config
from financas_sync.pluggy_client import PluggyClient, PluggyError
from financas_sync.report import render_report
from financas_sync.sync import collect

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def parse_period(argv: list[str]) -> tuple[date, date]:
    today = date.today()
    parser = argparse.ArgumentParser(prog="financas_sync", description="Exporta contas e transações do Meu Pluggy")
    parser.add_argument("--de", dest="date_from", type=date.fromisoformat, default=today.replace(day=1))
    parser.add_argument("--ate", dest="date_to", type=date.fromisoformat, default=today)
    args = parser.parse_args(argv)
    return args.date_from, args.date_to


def main(argv: list[str] | None = None) -> int:
    date_from, date_to = parse_period(sys.argv[1:] if argv is None else argv)
    try:
        config = load_config(PROJECT_ROOT / ".env", os.environ)
        client = PluggyClient(config.client_id, config.client_secret)
        accounts = collect(client, config.item_ids, date_from, date_to)
    except (ConfigError, PluggyError) as error:
        print(f"Erro: {error}", file=sys.stderr)
        return 1

    output_dir = PROJECT_ROOT / "data"
    output_dir.mkdir(exist_ok=True)
    base_name = f"export-{date_from.isoformat()}_{date_to.isoformat()}"
    (output_dir / f"{base_name}.json").write_text(
        json.dumps([asdict(account) for account in accounts], ensure_ascii=False, indent=2), encoding="utf-8"
    )
    report_path = output_dir / f"{base_name}.md"
    report_path.write_text(render_report(date_from, date_to, accounts), encoding="utf-8")
    transaction_count = sum(len(account.transactions) for account in accounts)
    print(f"{len(accounts)} contas, {transaction_count} transações. Relatório: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
