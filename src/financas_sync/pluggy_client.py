import json
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date
from typing import Any
from urllib.parse import urlencode

BASE_URL = "https://api.pluggy.ai"
USER_AGENT = "financas-sync/0.1"

JsonObject = dict[str, Any]
Transport = Callable[[str, str, dict[str, str], JsonObject | None], JsonObject]


class PluggyError(RuntimeError):
    pass


def urllib_transport(method: str, url: str, headers: dict[str, str], body: JsonObject | None) -> JsonObject:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json", "Accept": "application/json", "User-Agent": USER_AGENT, **headers},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise PluggyError(f"{method} {url.split('?')[0]} retornou {error.code}: {detail}") from error


class PluggyClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        transport: Transport = urllib_transport,
        base_url: str = BASE_URL,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._transport = transport
        self._base_url = base_url
        self._api_key: str | None = None

    def get_item(self, item_id: str) -> JsonObject:
        return self._get(f"/items/{item_id}")

    def list_investments(self, item_id: str) -> list[JsonObject]:
        return self._get_all_pages("/investments", {"itemId": item_id})

    def list_investment_transactions(self, investment_id: str, date_from: date, date_to: date) -> list[JsonObject]:
        return self._get_all_pages(
            f"/investments/{investment_id}/transactions",
            {"from": date_from.isoformat(), "to": date_to.isoformat()},
        )

    def list_loans(self, item_id: str) -> list[JsonObject]:
        return self._get_all_pages("/loans", {"itemId": item_id})

    def list_accounts(self, item_id: str) -> list[JsonObject]:
        return self._get_all_pages("/accounts", {"itemId": item_id})

    def list_bills(self, account_id: str) -> list[JsonObject]:
        return self._get_all_pages("/bills", {"accountId": account_id})

    def list_transactions(self, account_id: str, date_from: date, date_to: date) -> list[JsonObject]:
        query: str | None = "?" + urlencode(
            {"accountId": account_id, "dateFrom": date_from.isoformat(), "dateTo": date_to.isoformat()}
        )
        transactions: list[JsonObject] = []
        while query:
            page = self._get(f"/v2/transactions{query}")
            transactions.extend(page.get("results", []))
            query = page.get("next")
        return transactions

    def _get_all_pages(self, path: str, params: dict[str, str]) -> list[JsonObject]:
        results: list[JsonObject] = []
        page_number = 1
        while True:
            page = self._get(f"{path}?{urlencode({**params, 'page': page_number})}")
            results.extend(page.get("results", []))
            if page_number >= page.get("totalPages", 1):
                return results
            page_number += 1

    def _get(self, path_and_query: str) -> JsonObject:
        return self._transport("GET", f"{self._base_url}{path_and_query}", {"X-API-KEY": self._ensure_api_key()}, None)

    def _ensure_api_key(self) -> str:
        if self._api_key is None:
            response = self._transport(
                "POST",
                f"{self._base_url}/auth",
                {},
                {"clientId": self._client_id, "clientSecret": self._client_secret},
            )
            api_key = response.get("apiKey")
            if not api_key:
                raise PluggyError("Resposta de /auth veio sem apiKey")
            self._api_key = api_key
        return self._api_key
