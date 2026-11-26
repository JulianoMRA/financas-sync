from datetime import date
from typing import Any

from financas_sync.sync import collect

JsonObject = dict[str, Any]


class FakeClient:
    def __init__(self) -> None:
        self.bill_requests: list[str] = []

    def list_accounts(self, item_id: str) -> list[JsonObject]:
        return {
            "item-bank": [{"id": "acc-bank", "type": "BANK"}],
            "item-card": [{"id": "acc-card", "type": "CREDIT"}],
        }[item_id]

    def list_transactions(self, account_id: str, date_from: date, date_to: date) -> list[JsonObject]:
        return [{"id": f"tx-{account_id}"}]

    def list_bills(self, account_id: str) -> list[JsonObject]:
        self.bill_requests.append(account_id)
        return [{"id": f"bill-{account_id}"}]


def test_should_collect_accounts_from_every_item_and_bills_only_for_credit() -> None:
    client = FakeClient()

    collected = collect(client, ["item-bank", "item-card"], date(2026, 11, 1), date(2026, 11, 30))

    assert [data.account["id"] for data in collected] == ["acc-bank", "acc-card"]
    assert collected[0].transactions == [{"id": "tx-acc-bank"}]
    assert collected[0].bills == []
    assert collected[1].bills == [{"id": "bill-acc-card"}]
    assert client.bill_requests == ["acc-card"]
