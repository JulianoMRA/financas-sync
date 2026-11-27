import re
import tomllib
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from financas_sync.domain import Transaction, money

REVIEW = "revisar"
IGNORE = "Ignorar"
INCOME = "entrada"
OUTFLOW = "saida"


@dataclass(frozen=True)
class Rule:
    pattern: str
    category: str
    amount: Decimal | None = None
    direction: str | None = None
    account: str | None = None


@dataclass(frozen=True)
class Review:
    key: str
    category: str
    note: str | None = None


@dataclass(frozen=True)
class Categorization:
    category: str | None
    source: str | None = None
    note: str | None = None

    @property
    def needs_review(self) -> bool:
        return self.category is None or self.category == REVIEW


@dataclass(frozen=True)
class CategoryConfig:
    variable: tuple[str, ...]
    rules: tuple[Rule, ...] = ()
    pluggy: tuple[tuple[str, str], ...] = ()


def spend_amount(transaction: Transaction, is_card: bool) -> Decimal:
    return transaction.amount if is_card else -transaction.amount


def direction_of(transaction: Transaction, is_card: bool) -> str:
    return OUTFLOW if spend_amount(transaction, is_card) > 0 else INCOME


class Categorizer:
    def __init__(self, config: CategoryConfig, reviews: list[Review]) -> None:
        self._config = config
        self._reviews = {review.key: review for review in reviews}
        self._pluggy = dict(config.pluggy)

    @property
    def variable_categories(self) -> tuple[str, ...]:
        return self._config.variable

    def categorize(self, transaction: Transaction, account_nickname: str, is_card: bool) -> Categorization:
        review = self._reviews.get(transaction.key)
        if review:
            return Categorization(review.category, "revisao", review.note)
        for rule in self._config.rules:
            if self._matches(rule, transaction, account_nickname, is_card):
                return Categorization(rule.category, "regra")
        pluggy_category = self._pluggy.get(transaction.pluggy_category or "")
        if pluggy_category:
            return Categorization(pluggy_category, "pluggy")
        return Categorization(None)

    @staticmethod
    def _matches(rule: Rule, transaction: Transaction, account_nickname: str, is_card: bool) -> bool:
        if rule.account and rule.account.lower() != account_nickname.lower():
            return False
        if rule.direction and rule.direction != direction_of(transaction, is_card):
            return False
        if rule.amount is not None and abs(transaction.amount) != rule.amount:
            return False
        return re.search(rule.pattern, transaction.searchable_text, re.IGNORECASE) is not None


def load_category_config(path: Path) -> CategoryConfig:
    with path.open("rb") as file:
        data = tomllib.load(file)
    return parse_category_config(data)


def parse_category_config(data: dict[str, Any]) -> CategoryConfig:
    return CategoryConfig(
        variable=tuple(data.get("variaveis", [])),
        rules=tuple(
            Rule(
                pattern=entry["padrao"],
                category=entry["categoria"],
                amount=money(entry["valor"]) if "valor" in entry else None,
                direction=entry.get("tipo"),
                account=entry.get("conta"),
            )
            for entry in data.get("regra", [])
        ),
        pluggy=tuple(data.get("pluggy", {}).items()),
    )


def load_reviews(path: Path) -> list[Review]:
    if not path.exists():
        return []
    with path.open("rb") as file:
        data = tomllib.load(file)
    return [Review(entry["chave"], entry["categoria"], entry.get("nota")) for entry in data.get("revisao", [])]


def append_review(path: Path, review: Review) -> None:
    lines = ["", "[[revisao]]", f'chave = "{review.key}"', f"categoria = {toml_string(review.category)}"]
    if review.note:
        lines.append(f"nota = {toml_string(review.note)}")
    with path.open("a", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")


def toml_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'
