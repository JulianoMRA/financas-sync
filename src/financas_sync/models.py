from dataclasses import dataclass, field
from typing import Any

JsonObject = dict[str, Any]


@dataclass
class AccountData:
    account: JsonObject
    transactions: list[JsonObject] = field(default_factory=list)
    bills: list[JsonObject] = field(default_factory=list)


@dataclass
class InvestmentData:
    investment: JsonObject
    transactions: list[JsonObject] = field(default_factory=list)


@dataclass
class ItemData:
    item: JsonObject
    accounts: list[AccountData] = field(default_factory=list)
    investments: list[InvestmentData] = field(default_factory=list)
    loans: list[JsonObject] = field(default_factory=list)
