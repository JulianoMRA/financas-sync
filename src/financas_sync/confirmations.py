import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from financas_sync.categorize import toml_string

DONE = "feito"
CANCELLED = "cancelado"
STATES = (DONE, CANCELLED)


@dataclass(frozen=True)
class Confirmation:
    """Settles a planned item by hand when the bank data cannot (paid in cash, lumped, cancelled)."""

    item: str
    month: str
    state: str

    def __post_init__(self) -> None:
        if self.state not in STATES:
            raise ValueError(f"estado inválido: {self.state!r} (use {' ou '.join(STATES)})")


def state_of(confirmations: Iterable[Confirmation], item: str, month: str) -> str | None:
    state = None
    for confirmation in confirmations:
        if confirmation.item.lower() == item.lower() and confirmation.month == month:
            state = confirmation.state
    return state


def load_confirmations(path: Path) -> list[Confirmation]:
    if not path.exists():
        return []
    with path.open("rb") as file:
        data = tomllib.load(file)
    return [Confirmation(entry["item"], entry["mes"], entry["estado"]) for entry in data.get("confirmacao", [])]


def append_confirmation(path: Path, confirmation: Confirmation) -> None:
    lines = [
        "",
        "[[confirmacao]]",
        f"item = {toml_string(confirmation.item)}",
        f'mes = "{confirmation.month}"',
        f'estado = "{confirmation.state}"',
    ]
    with path.open("a", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")
