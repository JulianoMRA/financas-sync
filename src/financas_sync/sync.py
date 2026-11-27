from datetime import date, timedelta
from typing import Any, Protocol

from financas_sync.domain import (
    account_from_json,
    bill_from_json,
    investment_from_json,
    item_from_json,
    local_datetime,
    transaction_from_json,
)
from financas_sync.models import AccountData, InvestmentData, ItemData
from financas_sync.store import Store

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


BANK_DATA_KEY = "bank_data_at"
FIRST_SYNC_DAYS = 365
RESYNC_OVERLAP_DAYS = 35


def sync_window(today: date, last_sync: date | None) -> tuple[date, date]:
    if last_sync is None:
        return today - timedelta(days=FIRST_SYNC_DAYS), today
    return min(last_sync, today) - timedelta(days=RESYNC_OVERLAP_DAYS), today


def ingest(store: Store, items: list[ItemData], date_from: date, date_to: date) -> int:
    transaction_count = 0
    refreshed = [local_datetime(item.item["lastUpdatedAt"]) for item in items if item.item.get("lastUpdatedAt")]
    if refreshed:
        store.set_meta(BANK_DATA_KEY, min(refreshed).isoformat(timespec="minutes"))
    store.save_items([item_from_json(item.item) for item in items])
    for item in items:
        store.replace_investments(item.item["id"], [investment_from_json(data.investment) for data in item.investments])
        store.save_accounts([account_from_json(data.account) for data in item.accounts])
        for data in item.accounts:
            account_id = data.account["id"]
            transactions = [transaction_from_json(raw) for raw in data.transactions]
            raw_by_id = {raw["id"]: raw for raw in data.transactions}
            store.replace_transactions(account_id, date_from, date_to, transactions, raw_by_id)
            transaction_count += len(transactions)
            if data.account.get("type") == "CREDIT":
                store.replace_bills(account_id, [bill_from_json(raw, account_id) for raw in data.bills])
    return transaction_count
