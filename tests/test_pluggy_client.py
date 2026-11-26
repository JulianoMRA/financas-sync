from datetime import date
from typing import Any

import pytest

from financas_sync.pluggy_client import PluggyClient, PluggyError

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


def test_should_list_bills_of_credit_account() -> None:
    client, transport = make_client(
        [{"page": 1, "totalPages": 1, "results": [{"id": "bill-1", "totalAmount": 100.0}]}]
    )

    bills = client.list_bills("acc-card")

    assert bills == [{"id": "bill-1", "totalAmount": 100.0}]
    assert transport.calls[1][1] == "https://api.test/bills?accountId=acc-card&page=1"
