from pathlib import Path
from typing import Any

import pytest

from financas_sync.categorize import load_category_config, parse_category_config
from financas_sync.config import ConfigError
from financas_sync.planning import load_planning, parse_planning
from tests.test_painel import BASE_PLANNING


def planning_errors(data: dict[str, Any]) -> str:
    with pytest.raises(ConfigError) as error:
        parse_planning(data)
    return str(error.value)


def test_should_accept_a_valid_planning() -> None:
    parse_planning(
        {
            **BASE_PLANNING,
            "orcamento": [{"de": "2027-01", "limites": [{"nome": "Outros", "valor": 90, "categorias": ["Outros", "Saúde"]}]}],
            "planejado": [{"nome": "Roupa", "valor": 300, "data": "2026-12-16", "padrao": "INDITEX"}],
        }
    )


def test_should_name_the_entry_and_the_unknown_field() -> None:
    message = planning_errors({"saida": [{"nome": "Gasolina", "valor": 150}, {"nome": "Academia", "valor": 54, "dai": 19}]})

    assert '[[saida]] nº 2 ("Academia")' in message
    assert 'campo desconhecido "dai"' in message


def test_should_report_a_missing_required_field() -> None:
    assert 'falta o campo "valor"' in planning_errors({"entrada": [{"nome": "Bolsa", "dia": 28}]})


def test_should_reject_invalid_months_days_and_regex() -> None:
    message = planning_errors(
        {"assinatura": [{"nome": "Claro", "valor": 60, "dia": 32, "de": "2027-13", "padrao": "CLARO("}]}
    )

    assert '"dia"' in message
    assert '"de"' in message
    assert '"padrao"' in message


def test_should_reject_an_unknown_section() -> None:
    assert 'seção desconhecida "saidas"' in planning_errors({"saidas": []})


def test_should_reject_a_non_positive_amount() -> None:
    assert '"valor"' in planning_errors({"planejado": [{"nome": "Roupa", "valor": 0, "data": "2026-12-16"}]})


def test_should_validate_budget_limits() -> None:
    message = planning_errors({"orcamento": [{"de": "2027-01", "limites": [{"nome": "Lazer", "valr": 160}]}]})

    assert "[[orcamento]] nº 1" in message
    assert 'campo desconhecido "valr"' in message


def test_should_validate_category_rules() -> None:
    with pytest.raises(ConfigError, match='"tipo"'):
        parse_category_config({"regra": [{"padrao": "UBER", "categoria": "Transporte", "tipo": "debito"}]})


def test_should_name_the_file_when_the_toml_is_broken(tmp_path: Path) -> None:
    planning = tmp_path / "planejamento.toml"
    planning.write_text("[[saida]]\nnome = \n", encoding="utf-8")
    categories = tmp_path / "categorias.toml"
    categories.write_text('variaveis = ["Lazer"]\n[[regra]]\npadrao = "X"\n', encoding="utf-8")

    with pytest.raises(ConfigError, match="planejamento.toml"):
        load_planning(planning)
    with pytest.raises(ConfigError, match='(?s)categorias.toml.*falta o campo "categoria"'):
        load_category_config(categories)


def test_should_reject_a_tolerance_outside_zero_and_one() -> None:
    message = planning_errors({"saida": [{"nome": "Claro", "valor": 60, "tolerancia": 1.5}]})

    assert '"tolerancia" deve ser número de 0 a 1' in message
