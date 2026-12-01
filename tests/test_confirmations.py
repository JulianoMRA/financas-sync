from pathlib import Path

import pytest

from financas_sync.confirmations import CANCELLED, DONE, Confirmation, append_confirmation, load_confirmations, state_of


def test_should_append_confirmations_and_load_them_back(tmp_path: Path) -> None:
    path = tmp_path / "revisoes.toml"
    path.write_text('[[revisao]]\nchave = "abc12345"\ncategoria = "Lazer"\n', encoding="utf-8")

    append_confirmation(path, Confirmation("Mesada da Vó Zélia", "2026-12", DONE))
    append_confirmation(path, Confirmation('Viagem "Juazeiro"', "2027-01", CANCELLED))

    assert load_confirmations(path) == [
        Confirmation("Mesada da Vó Zélia", "2026-12", DONE),
        Confirmation('Viagem "Juazeiro"', "2027-01", CANCELLED),
    ]


def test_should_load_nothing_when_file_is_missing(tmp_path: Path) -> None:
    assert load_confirmations(tmp_path / "nao-existe.toml") == []


def test_should_reject_an_unknown_state() -> None:
    with pytest.raises(ValueError, match="estado"):
        Confirmation("Mesada", "2026-12", "talvez")


def test_should_use_the_latest_confirmation_for_an_item_and_month() -> None:
    confirmations = [Confirmation("Viagem", "2027-01", CANCELLED), Confirmation("Viagem", "2027-01", DONE)]

    assert state_of(confirmations, "viagem", "2027-01") == DONE
    assert state_of(confirmations, "Viagem", "2027-02") is None
