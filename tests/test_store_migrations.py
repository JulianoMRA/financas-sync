import sqlite3
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from financas_sync.domain import BankItem, Investment, investment_from_json, item_from_json
from financas_sync.models import AccountData, InvestmentData, ItemData
from financas_sync.store import SCHEMA_VERSION, Store
from financas_sync.sync import ingest

LEGACY_SCHEMA = """
CREATE TABLE accounts (id TEXT PRIMARY KEY, item_id TEXT, kind TEXT, name TEXT, number TEXT,
    balance TEXT, credit_limit TEXT, available_limit TEXT);
CREATE TABLE transactions (id TEXT PRIMARY KEY, account_id TEXT, date TEXT, description TEXT, amount TEXT,
    pluggy_category TEXT, operation_type TEXT, bill_month TEXT,
    installment_number INTEGER, total_installments INTEGER, counterpart TEXT);
CREATE TABLE bills (id TEXT PRIMARY KEY, account_id TEXT, due_date TEXT, closing_date TEXT, total TEXT, paid TEXT);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
INSERT INTO transactions VALUES ('old-tx', 'acc-1', '2026-11-10', 'iFood', '-30.00', NULL, NULL, NULL, NULL, NULL, NULL);
"""

ITEM_JSON = {
    "id": "item-1",
    "status": "UPDATED",
    "executionStatus": "SUCCESS",
    "lastUpdatedAt": "2026-11-26T23:29:44.942Z",
    "consentExpiresAt": "2027-11-26T23:32:16.171Z",
    "connector": {"name": "MeuPluggy"},
}
INVESTMENT_JSON = {
    "id": "inv-1",
    "itemId": "item-1",
    "name": "CDB - NU FINANCEIRA",
    "type": "FIXED_INCOME",
    "subtype": "CDB",
    "balance": 420.76,
    "status": "ACTIVE",
    "dueDate": "2028-11-10T03:00:00.000Z",
}


def test_should_create_a_new_database_at_the_latest_schema(tmp_path: Path) -> None:
    store = Store(tmp_path / "new.db")

    assert store.get_meta("schema_version") == str(SCHEMA_VERSION)
    assert store.items() == [] and store.investments() == []
    store.close()


def test_should_migrate_an_old_database_keeping_its_data(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    connection = sqlite3.connect(path)
    connection.executescript(LEGACY_SCHEMA)
    connection.close()

    store = Store(path)

    assert [transaction.id for transaction in store.transactions()] == ["old-tx"]
    assert store.raw_transaction("old-tx") is None
    assert store.get_meta("schema_version") == str(SCHEMA_VERSION)
    store.close()


def test_should_read_bank_items_and_investments_from_pluggy() -> None:
    assert item_from_json(ITEM_JSON) == BankItem(
        id="item-1",
        connector="MeuPluggy",
        status="UPDATED",
        execution_status="SUCCESS",
        last_updated_at=datetime(2026, 11, 26, 20, 29),
        consent_expires_at=date(2027, 11, 26),
    )
    assert investment_from_json(INVESTMENT_JSON) == Investment(
        id="inv-1",
        item_id="item-1",
        name="CDB - NU FINANCEIRA",
        kind="FIXED_INCOME",
        subtype="CDB",
        balance=Decimal("420.76"),
        status="ACTIVE",
        due_date=date(2028, 11, 10),
    )


def test_should_ingest_items_investments_and_raw_transactions(tmp_path: Path) -> None:
    store = Store(tmp_path / "test.db")
    raw_transaction = {"id": "tx-1", "accountId": "acc-1", "date": "2026-11-10T03:00:00.000Z", "amount": -30, "status": "POSTED"}
    item = ItemData(
        item=ITEM_JSON,
        accounts=[AccountData(account={"id": "acc-1", "type": "BANK", "balance": 100}, transactions=[raw_transaction])],
        investments=[InvestmentData(investment=INVESTMENT_JSON)],
    )

    ingest(store, [item], date(2026, 11, 1), date(2026, 11, 26))

    assert [bank.status for bank in store.items()] == ["UPDATED"]
    assert [investment.balance for investment in store.investments()] == [Decimal("420.76")]
    assert store.raw_transaction("tx-1") == raw_transaction
    store.close()


def test_should_fill_the_bill_of_stored_transactions_from_their_raw_json(tmp_path: Path) -> None:
    path = tmp_path / "v2.db"
    connection = sqlite3.connect(path)
    connection.executescript(LEGACY_SCHEMA)
    connection.executescript(
        """
        ALTER TABLE transactions ADD COLUMN raw TEXT;
        CREATE TABLE items (id TEXT PRIMARY KEY, connector TEXT, status TEXT, execution_status TEXT,
            last_updated_at TEXT, consent_expires_at TEXT);
        CREATE TABLE investments (id TEXT PRIMARY KEY, item_id TEXT, name TEXT, kind TEXT, subtype TEXT,
            balance TEXT, status TEXT, due_date TEXT);
        INSERT INTO meta VALUES ('schema_version', '2');
        INSERT INTO transactions VALUES ('card-tx', 'card-1', '2026-11-10', 'Uber', '12.00', NULL, NULL, '2026-11', NULL, NULL, NULL,
            '{"id": "card-tx", "creditCardMetadata": {"billId": "bill-9"}}');
        """
    )
    connection.close()

    store = Store(path)

    assert {transaction.id: transaction.bill_id for transaction in store.transactions()} == {"old-tx": None, "card-tx": "bill-9"}
    store.close()


def test_should_store_the_bill_of_each_synced_card_transaction(tmp_path: Path) -> None:
    store = Store(tmp_path / "test.db")
    item = ItemData(
        item={"id": "item-1"},
        accounts=[
            AccountData(
                account={"id": "card-1", "type": "CREDIT", "name": "GOLD", "number": "1111", "balance": 10},
                transactions=[
                    {
                        "id": "tx-1",
                        "accountId": "card-1",
                        "date": "2026-11-10T03:00:00.000Z",
                        "amount": 10,
                        "creditCardMetadata": {"billForecastDate": "2026-11", "billId": "bill-1"},
                    }
                ],
                bills=[],
            )
        ],
    )

    ingest(store, [item], date(2026, 11, 1), date(2026, 11, 26))

    assert [transaction.bill_id for transaction in store.transactions()] == ["bill-1"]
    store.close()
