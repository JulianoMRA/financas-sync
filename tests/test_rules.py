from datetime import date
from decimal import Decimal
from pathlib import Path

from financas_sync.categorize import Rule, append_rule, load_category_config, parse_category_config, preview_rule
from financas_sync.domain import Transaction

CONFIG = parse_category_config(
    {
        "variaveis": ["Namoro", "Alimentação"],
        "regra": [{"padrao": "IFD |iFood", "categoria": "Alimentação"}],
    }
)


def transaction(tx_id: str, description: str, amount: str, counterpart: str | None = None) -> Transaction:
    return Transaction(tx_id, "nu", date(2026, 11, 20), description, Decimal(amount), counterpart=counterpart)


TRANSACTIONS = [
    transaction("ana-in", "Transferência Recebida", "35.00", "ANA PEREIRA SOUZA"),
    transaction("ana-out", "Pix enviado", "-80.00", "ANA PEREIRA SOUZA"),
    transaction("ifood-ana", "iFood ANA PEREIRA", "-40.00"),
    transaction("uber", "UBER *TRIP", "-12.00"),
]


def preview(rule: Rule) -> tuple[list[str], dict[str, int]]:
    result = preview_rule(CONFIG, rule, TRANSACTIONS, nickname=lambda tx: "Nubank", is_card=lambda tx: False)
    return [tx.id for tx in result.matches], result.shadowed


def test_should_list_what_a_new_rule_would_catch() -> None:
    matches, shadowed = preview(Rule("ANA PEREIRA", "Namoro", direction="entrada"))

    assert matches == ["ana-in"]
    assert shadowed == {}


def test_should_warn_when_an_earlier_rule_wins_for_some_transactions() -> None:
    matches, shadowed = preview(Rule("ANA PEREIRA", "Namoro"))

    assert matches == ["ana-in", "ana-out"]
    assert shadowed == {"IFD |iFood": 1}


def test_should_append_the_rule_and_read_it_back(tmp_path: Path) -> None:
    path = tmp_path / "categorias.toml"
    path.write_text('variaveis = ["Namoro"]\n', encoding="utf-8")

    append_rule(path, Rule('ANA "S"', "Namoro", amount=Decimal("35.00"), direction="entrada", account="Nubank"))

    assert load_category_config(path).rules == (
        Rule('ANA "S"', "Namoro", amount=Decimal("35.00"), direction="entrada", account="Nubank"),
    )


def test_should_put_a_rule_first_so_it_wins_over_the_others(tmp_path: Path) -> None:
    path = tmp_path / "categorias.toml"
    path.write_text(
        '# Regras\nvariaveis = ["Namoro"]\n\n[[regra]]\npadrao = "ANA|JOSE"\ncategoria = "revisar"\n', encoding="utf-8"
    )

    append_rule(path, Rule("ANA PEREIRA", "Namoro", direction="entrada"), first=True)

    assert [rule.pattern for rule in load_category_config(path).rules] == ["ANA PEREIRA", "ANA|JOSE"]


def test_should_not_report_shadowing_for_a_rule_that_goes_first() -> None:
    result = preview_rule(CONFIG, Rule("ANA PEREIRA", "Namoro"), TRANSACTIONS, lambda tx: "Nubank", lambda tx: False, first=True)

    assert [tx.id for tx in result.matches] == ["ana-in", "ana-out", "ifood-ana"]
    assert result.shadowed == {}
