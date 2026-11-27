from datetime import date
from typing import Any

from financas_sync.sync import collect

JsonObject = dict[str, Any]


class FakeClient:
    def __init__(self) -> None:
        self.bill_requests: list[str] = []
        self.investment_transaction_requests: list[tuple[str, date, date]] = []

    def get_item(self, item_id: str) -> JsonObject:
        return {"id": item_id, "consentExpiresAt": "2027-11-26T00:00:00.000Z"}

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

    def list_investments(self, item_id: str) -> list[JsonObject]:
        return [{"id": f"inv-{item_id}"}] if item_id == "item-bank" else []

    def list_investment_transactions(self, investment_id: str, date_from: date, date_to: date) -> list[JsonObject]:
        self.investment_transaction_requests.append((investment_id, date_from, date_to))
        return [{"id": f"itx-{investment_id}"}]

    def list_loans(self, item_id: str) -> list[JsonObject]:
        return [{"id": "loan-1"}] if item_id == "item-card" else []


def test_should_group_accounts_investments_and_loans_by_item() -> None:
    client = FakeClient()

    collected = collect(client, ["item-bank", "item-card"], date(2026, 11, 1), date(2026, 11, 30))

    bank_item, card_item = collected
    assert bank_item.item["id"] == "item-bank"
    assert [data.account["id"] for data in bank_item.accounts] == ["acc-bank"]
    assert bank_item.accounts[0].transactions == [{"id": "tx-acc-bank"}]
    assert bank_item.investments[0].investment == {"id": "inv-item-bank"}
    assert bank_item.investments[0].transactions == [{"id": "itx-inv-item-bank"}]
    assert card_item.loans == [{"id": "loan-1"}]


def test_should_fetch_bills_only_for_credit_accounts() -> None:
    client = FakeClient()

    collected = collect(client, ["item-bank", "item-card"], date(2026, 11, 1), date(2026, 11, 30))

    assert collected[0].accounts[0].bills == []
    assert collected[1].accounts[0].bills == [{"id": "bill-acc-card"}]
    assert client.bill_requests == ["acc-card"]


def test_should_request_investment_transactions_for_the_same_period() -> None:
    client = FakeClient()

    collect(client, ["item-bank"], date(2026, 11, 1), date(2026, 11, 30))

    assert client.investment_transaction_requests == [("inv-item-bank", date(2026, 11, 1), date(2026, 11, 30))]
