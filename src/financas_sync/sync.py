from datetime import date
from typing import Any, Protocol

from financas_sync.models import AccountData, InvestmentData, ItemData

JsonObject = dict[str, Any]


class FinancialDataSource(Protocol):
    def get_item(self, item_id: str) -> JsonObject: ...

    def list_accounts(self, item_id: str) -> list[JsonObject]: ...

    def list_transactions(self, account_id: str, date_from: date, date_to: date) -> list[JsonObject]: ...

    def list_bills(self, account_id: str) -> list[JsonObject]: ...

    def list_investments(self, item_id: str) -> list[JsonObject]: ...

    def list_investment_transactions(self, investment_id: str, date_from: date, date_to: date) -> list[JsonObject]: ...

    def list_loans(self, item_id: str) -> list[JsonObject]: ...


def collect(client: FinancialDataSource, item_ids: list[str], date_from: date, date_to: date) -> list[ItemData]:
    return [collect_item(client, item_id, date_from, date_to) for item_id in item_ids]


def collect_item(client: FinancialDataSource, item_id: str, date_from: date, date_to: date) -> ItemData:
    accounts = [
        AccountData(
            account=account,
            transactions=client.list_transactions(account["id"], date_from, date_to),
            bills=client.list_bills(account["id"]) if account.get("type") == "CREDIT" else [],
        )
        for account in client.list_accounts(item_id)
    ]
    investments = [
        InvestmentData(
            investment=investment,
            transactions=client.list_investment_transactions(investment["id"], date_from, date_to),
        )
        for investment in client.list_investments(item_id)
    ]
    return ItemData(
        item=client.get_item(item_id),
        accounts=accounts,
        investments=investments,
        loans=client.list_loans(item_id),
    )
