import re
import tomllib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from financas_sync.config import ConfigError
from financas_sync.domain import Transaction, money
from financas_sync.validation import validate_categories

REVIEW = "revisar"
IGNORE = "Ignorar"
INCOME = "entrada"
OUTFLOW = "saida"
REVIEW_MATCH_DAYS = 5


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
    account_id: str | None = None
    on: date | None = None
    amount: Decimal | None = None
    description: str | None = None

    def same_purchase(self, transaction: Transaction) -> bool:
        """A pending transaction may post with another date, and so another key; match it by content near the original day."""
        if self.on is None or self.account_id != transaction.account_id or self.amount != transaction.amount:
            return False
        if abs((transaction.date - self.on).days) > REVIEW_MATCH_DAYS:
            return False
        return normalized(self.description or "") == normalized(transaction.description)


def normalized(text: str) -> str:
    return " ".join(text.lower().split())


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
    def __init__(
        self, config: CategoryConfig, reviews: list[Review], transactions: Iterable[Transaction] = ()
    ) -> None:
        self._config = config
        self._reviews = {review.key: review for review in reviews}
        live_keys = {transaction.key for transaction in transactions}
        self._unmatched = [review for review in reviews if review.key not in live_keys]
        self._pluggy = dict(config.pluggy)

    @property
    def variable_categories(self) -> tuple[str, ...]:
        return self._config.variable

    def categorize(self, transaction: Transaction, account_nickname: str, is_card: bool) -> Categorization:
        review = self.review_for(transaction)
        if review:
            return Categorization(review.category, "revisao", review.note)
        for rule in self._config.rules:
            if rule_matches(rule, transaction, account_nickname, is_card):
                return Categorization(rule.category, "regra")
        pluggy_category = self._pluggy.get(transaction.pluggy_category or "")
        if pluggy_category:
            return Categorization(pluggy_category, "pluggy")
        return Categorization(None)

    def review_for(self, transaction: Transaction) -> Review | None:
        exact = self._reviews.get(transaction.key)
        if exact:
            return exact
        return next((review for review in self._unmatched if review.same_purchase(transaction)), None)

    def orphan_reviews(self, transactions: list[Transaction]) -> list[Review]:
        """Reviews that lost their transaction, ignoring those older than the stored history."""
        if not transactions:
            return []
        oldest = min(transaction.date for transaction in transactions)
        keys = {transaction.key for transaction in transactions}
        return [
            review
            for review in self._reviews.values()
            if review.on is not None
            and review.on >= oldest
            and review.key not in keys
            and not any(review.same_purchase(transaction) for transaction in transactions)
        ]



def rule_matches(rule: Rule, transaction: Transaction, account_nickname: str, is_card: bool) -> bool:
    if rule.account and rule.account.lower() != account_nickname.lower():
        return False
    if rule.direction and rule.direction != direction_of(transaction, is_card):
        return False
    if rule.amount is not None and abs(transaction.amount) != rule.amount:
        return False
    return re.search(rule.pattern, transaction.searchable_text, re.IGNORECASE) is not None


def load_category_config(path: Path) -> CategoryConfig:
    try:
        with path.open("rb") as file:
            return parse_category_config(tomllib.load(file))
    except (tomllib.TOMLDecodeError, ConfigError) as error:
        raise ConfigError(f"{path.name}:\n{error}") from error


def parse_category_config(data: dict[str, Any]) -> CategoryConfig:
    validate_categories(data)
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
    return [
        Review(
            entry["chave"],
            entry["categoria"],
            entry.get("nota"),
            account_id=entry.get("conta"),
            on=date.fromisoformat(entry["data"]) if "data" in entry else None,
            amount=money(entry["valor"]) if "valor" in entry else None,
            description=entry.get("descricao"),
        )
        for entry in data.get("revisao", [])
    ]


def append_review(path: Path, review: Review) -> None:
    lines = ["", "[[revisao]]", f'chave = "{review.key}"', f"categoria = {toml_string(review.category)}"]
    if review.note:
        lines.append(f"nota = {toml_string(review.note)}")
    if review.account_id is not None:
        lines.append(f"conta = {toml_string(review.account_id)}")
    if review.on is not None:
        lines.append(f'data = "{review.on.isoformat()}"')
    if review.amount is not None:
        lines.append(f'valor = "{review.amount}"')
    if review.description is not None:
        lines.append(f"descricao = {toml_string(review.description)}")
    with path.open("a", encoding="utf-8") as file:
        file.write("\n".join(lines) + "\n")


def toml_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


@dataclass(frozen=True)
class RulePreview:
    matches: tuple[Transaction, ...]
    shadowed: dict[str, int]


def preview_rule(
    config: CategoryConfig,
    rule: Rule,
    transactions: Iterable[Transaction],
    nickname: Callable[[Transaction], str],
    is_card: Callable[[Transaction], bool],
    first: bool = False,
) -> RulePreview:
    """What a new rule would catch; the first matching rule wins, so one added at the end loses to earlier ones."""
    earlier_rules = () if first else config.rules
    matches: list[Transaction] = []
    shadowed: dict[str, int] = {}
    for transaction in transactions:
        if not rule_matches(rule, transaction, nickname(transaction), is_card(transaction)):
            continue
        earlier = next(
            (other for other in earlier_rules if rule_matches(other, transaction, nickname(transaction), is_card(transaction))),
            None,
        )
        if earlier is None:
            matches.append(transaction)
        else:
            shadowed[earlier.pattern] = shadowed.get(earlier.pattern, 0) + 1
    return RulePreview(tuple(matches), shadowed)


RULE_HEADER = "[[regra]]"


def rule_block(rule: Rule) -> list[str]:
    lines = [RULE_HEADER, f"padrao = {toml_string(rule.pattern)}", f"categoria = {toml_string(rule.category)}"]
    if rule.amount is not None:
        lines.append(f"valor = {rule.amount}")
    if rule.direction is not None:
        lines.append(f"tipo = {toml_string(rule.direction)}")
    if rule.account is not None:
        lines.append(f"conta = {toml_string(rule.account)}")
    return lines


def append_rule(path: Path, rule: Rule, first: bool = False) -> None:
    lines = path.read_text(encoding="utf-8").splitlines()
    position = next((index for index, line in enumerate(lines) if line.strip() == RULE_HEADER), None) if first else None
    if position is None:
        lines += ["", *rule_block(rule)]
    else:
        lines[position:position] = [*rule_block(rule), ""]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
