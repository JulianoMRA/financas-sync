from datetime import date
from typing import Any, Protocol

from financas_sync.report import AccountData

JsonObject = dict[str, Any]


class AccountSource(Protocol):
    def list_accounts(self, item_id: str) -> list[JsonObject]: ...

    def list_transactions(self, account_id: str, date_from: date, date_to: date) -> list[JsonObject]: ...

    def list_bills(self, account_id: str) -> list[JsonObject]: ...


def collect(client: AccountSource, item_ids: list[str], date_from: date, date_to: date) -> list[AccountData]:
    collected: list[AccountData] = []
    for item_id in item_ids:
        for account in client.list_accounts(item_id):
            transactions = client.list_transactions(account["id"], date_from, date_to)
            bills = client.list_bills(account["id"]) if account.get("type") == "CREDIT" else []
            collected.append(AccountData(account=account, transactions=transactions, bills=bills))
    return collected
