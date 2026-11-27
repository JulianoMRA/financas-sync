from datetime import date
from typing import Any

import pytest

from financas_sync.pluggy_client import PluggyClient, PluggyError, retrying

JsonObject = dict[str, Any]


class FakeTransport:
    def __init__(self, responses: list[JsonObject]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, str, dict[str, str], JsonObject | None]] = []

    def __call__(
        self, method: str, url: str, headers: dict[str, str], body: JsonObject | None
    ) -> JsonObject:
        self.calls.append((method, url, headers, body))
        return self._responses.pop(0)


def make_client(responses: list[JsonObject]) -> tuple[PluggyClient, FakeTransport]:
    transport = FakeTransport([{"apiKey": "key-1"}, *responses])
    client = PluggyClient("client-id", "client-secret", transport=transport, base_url="https://api.test")
    return client, transport


def test_should_authenticate_once_and_send_api_key_header() -> None:
    client, transport = make_client(
        [
            {"page": 1, "totalPages": 1, "results": [{"id": "acc-1"}]},
            {"page": 1, "totalPages": 1, "results": [{"id": "acc-2"}]},
        ]
    )

    client.list_accounts("item-1")
    client.list_accounts("item-2")

    auth_call, first_get, second_get = transport.calls
    assert auth_call[0] == "POST"
    assert auth_call[1] == "https://api.test/auth"
    assert auth_call[3] == {"clientId": "client-id", "clientSecret": "client-secret"}
    assert first_get[2] == {"X-API-KEY": "key-1"}
    assert second_get[2] == {"X-API-KEY": "key-1"}


def test_should_raise_when_auth_response_has_no_api_key() -> None:
    transport = FakeTransport([{}])
    client = PluggyClient("id", "secret", transport=transport, base_url="https://api.test")

    with pytest.raises(PluggyError, match="apiKey"):
        client.list_accounts("item-1")


def test_should_fetch_every_page_of_accounts() -> None:
    client, transport = make_client(
        [
            {"page": 1, "totalPages": 2, "results": [{"id": "acc-1"}]},
            {"page": 2, "totalPages": 2, "results": [{"id": "acc-2"}]},
        ]
    )

    accounts = client.list_accounts("item-1")

    assert [account["id"] for account in accounts] == ["acc-1", "acc-2"]
    assert transport.calls[1][1] == "https://api.test/accounts?itemId=item-1&page=1"
    assert transport.calls[2][1] == "https://api.test/accounts?itemId=item-1&page=2"


def test_should_follow_transaction_cursor_until_next_is_null() -> None:
    client, transport = make_client(
        [
            {"results": [{"id": "tx-1"}], "next": "?accountId=acc-1&after=cursor-2"},
            {"results": [{"id": "tx-2"}], "next": None},
        ]
    )

    transactions = client.list_transactions("acc-1", date(2026, 11, 1), date(2026, 11, 30))

    assert [transaction["id"] for transaction in transactions] == ["tx-1", "tx-2"]
    assert (
        transport.calls[1][1]
        == "https://api.test/v2/transactions?accountId=acc-1&dateFrom=2026-11-01&dateTo=2026-11-30"
    )
    assert transport.calls[2][1] == "https://api.test/v2/transactions?accountId=acc-1&after=cursor-2"


def test_should_get_item_by_id() -> None:
    client, transport = make_client([{"id": "item-1", "consentExpiresAt": "2027-11-26T00:00:00.000Z"}])

    item = client.get_item("item-1")

    assert item["consentExpiresAt"] == "2027-11-26T00:00:00.000Z"
    assert transport.calls[1][1] == "https://api.test/items/item-1"


def test_should_list_investments_of_item() -> None:
    client, transport = make_client([{"page": 1, "totalPages": 1, "results": [{"id": "inv-1"}]}])

    investments = client.list_investments("item-1")

    assert investments == [{"id": "inv-1"}]
    assert transport.calls[1][1] == "https://api.test/investments?itemId=item-1&page=1"


def test_should_list_investment_transactions_in_period() -> None:
    client, transport = make_client([{"page": 1, "totalPages": 1, "results": [{"id": "itx-1"}]}])

    transactions = client.list_investment_transactions("inv-1", date(2026, 11, 1), date(2026, 11, 30))

    assert transactions == [{"id": "itx-1"}]
    assert transport.calls[1][1] == "https://api.test/investments/inv-1/transactions?from=2026-11-01&to=2026-11-30&page=1"


def test_should_list_loans_of_item() -> None:
    client, transport = make_client([{"page": 1, "totalPages": 1, "results": []}])

    assert client.list_loans("item-1") == []
    assert transport.calls[1][1] == "https://api.test/loans?itemId=item-1&page=1"


def test_should_list_bills_of_credit_account() -> None:
    client, transport = make_client(
        [{"page": 1, "totalPages": 1, "results": [{"id": "bill-1", "totalAmount": 100.0}]}]
    )

    bills = client.list_bills("acc-card")

    assert bills == [{"id": "bill-1", "totalAmount": 100.0}]
    assert transport.calls[1][1] == "https://api.test/bills?accountId=acc-card&page=1"


class FlakyTransport:
    def __init__(self, outcomes: list[JsonObject | PluggyError]) -> None:
        self._outcomes = list(outcomes)
        self.calls = 0

    def __call__(self, method: str, url: str, headers: dict[str, str], body: JsonObject | None) -> JsonObject:
        self.calls += 1
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, PluggyError):
            raise outcome
        return outcome


def test_should_retry_rate_limits_and_server_errors_with_growing_waits() -> None:
    waits: list[float] = []
    flaky = FlakyTransport([PluggyError("limite", status=429), PluggyError("fora do ar", status=503), {"ok": True}])

    response = retrying(flaky, attempts=3, sleep=waits.append)("GET", "https://api.test/x", {}, None)

    assert response == {"ok": True}
    assert flaky.calls == 3
    assert waits == [1.0, 2.0]


def test_should_retry_network_failures() -> None:
    flaky = FlakyTransport([PluggyError("sem rede"), {"ok": True}])

    assert retrying(flaky, attempts=2, sleep=lambda _: None)("GET", "https://api.test/x", {}, None) == {"ok": True}


def test_should_not_retry_client_errors() -> None:
    flaky = FlakyTransport([PluggyError("proibido", status=403), {"ok": True}])

    with pytest.raises(PluggyError, match="proibido"):
        retrying(flaky, attempts=3, sleep=lambda _: None)("GET", "https://api.test/x", {}, None)
    assert flaky.calls == 1


def test_should_give_up_after_the_last_attempt() -> None:
    flaky = FlakyTransport([PluggyError("fora", status=500), PluggyError("fora", status=500)])

    with pytest.raises(PluggyError, match="fora"):
        retrying(flaky, attempts=2, sleep=lambda _: None)("GET", "https://api.test/x", {}, None)
