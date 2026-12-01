import json
import sqlite3
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from financas_sync.domain import Account, BankItem, Bill, Investment, Transaction

JsonObject = dict[str, Any]
SCHEMA_VERSION_KEY = "schema_version"

# Each migration takes the database from the previous version to the next; never edit one that already shipped.
MIGRATIONS = (
    """
    CREATE TABLE IF NOT EXISTS accounts (
        id TEXT PRIMARY KEY, item_id TEXT, kind TEXT, name TEXT, number TEXT,
        balance TEXT, credit_limit TEXT, available_limit TEXT
    );
    CREATE TABLE IF NOT EXISTS transactions (
        id TEXT PRIMARY KEY, account_id TEXT, date TEXT, description TEXT, amount TEXT,
        pluggy_category TEXT, operation_type TEXT, bill_month TEXT,
        installment_number INTEGER, total_installments INTEGER, counterpart TEXT
    );
    CREATE TABLE IF NOT EXISTS bills (
        id TEXT PRIMARY KEY, account_id TEXT, due_date TEXT, closing_date TEXT, total TEXT, paid TEXT
    );
    CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
    """,
    """
    ALTER TABLE transactions ADD COLUMN raw TEXT;
    CREATE TABLE items (
        id TEXT PRIMARY KEY, connector TEXT, status TEXT, execution_status TEXT,
        last_updated_at TEXT, consent_expires_at TEXT
    );
    CREATE TABLE investments (
        id TEXT PRIMARY KEY, item_id TEXT, name TEXT, kind TEXT, subtype TEXT,
        balance TEXT, status TEXT, due_date TEXT
    );
    """,
    """
    ALTER TABLE transactions ADD COLUMN bill_id TEXT;
    UPDATE transactions SET bill_id = json_extract(raw, '$.creditCardMetadata.billId') WHERE raw IS NOT NULL;
    """,
)
SCHEMA_VERSION = len(MIGRATIONS)
TRANSACTION_COLUMNS = (
    "id, account_id, date, description, amount, pluggy_category, operation_type, bill_month, "
    "installment_number, total_installments, counterpart, raw, bill_id"
)


def optional_decimal(value: str | None) -> Decimal | None:
    return Decimal(value) if value is not None else None


def optional_text(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


def optional_iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


class Store:
    def __init__(self, path: Path) -> None:
        self._connection = sqlite3.connect(path)
        self._migrate()

    def _current_version(self) -> int:
        has_meta = self._connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
        if not has_meta:
            return 0
        stored = self.get_meta(SCHEMA_VERSION_KEY)
        # Databases created before versioning already have the first schema.
        return int(stored) if stored else 1

    def _migrate(self) -> None:
        for version in range(self._current_version(), SCHEMA_VERSION):
            with self._connection:
                self._connection.executescript(MIGRATIONS[version])
                self._connection.execute(
                    "INSERT OR REPLACE INTO meta VALUES (?, ?)", (SCHEMA_VERSION_KEY, str(version + 1))
                )

    def close(self) -> None:
        self._connection.close()

    def save_accounts(self, accounts: list[Account]) -> None:
        with self._connection:
            self._connection.executemany(
                "INSERT OR REPLACE INTO accounts VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        account.id,
                        account.item_id,
                        account.kind,
                        account.name,
                        account.number,
                        str(account.balance),
                        optional_text(account.credit_limit),
                        optional_text(account.available_limit),
                    )
                    for account in accounts
                ],
            )

    def replace_bills(self, account_id: str, bills: list[Bill]) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM bills WHERE account_id = ?", (account_id,))
            self._connection.executemany(
                "INSERT OR REPLACE INTO bills VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        bill.id,
                        bill.account_id,
                        bill.due_date.isoformat(),
                        bill.closing_date.isoformat() if bill.closing_date else None,
                        str(bill.total),
                        str(bill.paid),
                    )
                    for bill in bills
                ],
            )

    def replace_transactions(
        self,
        account_id: str,
        date_from: date,
        date_to: date,
        transactions: list[Transaction],
        raw_by_id: Mapping[str, JsonObject] | None = None,
    ) -> None:
        # Pending transactions may change id when they post, so the whole window is rewritten.
        raw_by_id = raw_by_id or {}
        with self._connection:
            self._connection.execute(
                "DELETE FROM transactions WHERE account_id = ? AND date BETWEEN ? AND ?",
                (account_id, date_from.isoformat(), date_to.isoformat()),
            )
            self._connection.executemany(
                f"INSERT OR REPLACE INTO transactions ({TRANSACTION_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        transaction.id,
                        transaction.account_id,
                        transaction.date.isoformat(),
                        transaction.description,
                        str(transaction.amount),
                        transaction.pluggy_category,
                        transaction.operation_type,
                        transaction.bill_month,
                        transaction.installment_number,
                        transaction.total_installments,
                        transaction.counterpart,
                        json.dumps(raw_by_id[transaction.id], ensure_ascii=False) if transaction.id in raw_by_id else None,
                        transaction.bill_id,
                    )
                    for transaction in transactions
                ],
            )

    def raw_transaction(self, transaction_id: str) -> JsonObject | None:
        row = self._connection.execute("SELECT raw FROM transactions WHERE id = ?", (transaction_id,)).fetchone()
        return json.loads(row[0]) if row and row[0] else None

    def save_items(self, items: list[BankItem]) -> None:
        with self._connection:
            self._connection.executemany(
                "INSERT OR REPLACE INTO items VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (
                        item.id,
                        item.connector,
                        item.status,
                        item.execution_status,
                        optional_iso(item.last_updated_at),
                        optional_iso(item.consent_expires_at),
                    )
                    for item in items
                ],
            )

    def items(self) -> list[BankItem]:
        rows = self._connection.execute("SELECT * FROM items ORDER BY id").fetchall()
        return [
            BankItem(
                id=row[0],
                connector=row[1],
                status=row[2],
                execution_status=row[3],
                last_updated_at=datetime.fromisoformat(row[4]) if row[4] else None,
                consent_expires_at=date.fromisoformat(row[5]) if row[5] else None,
            )
            for row in rows
        ]

    def replace_investments(self, item_id: str, investments: list[Investment]) -> None:
        with self._connection:
            self._connection.execute("DELETE FROM investments WHERE item_id = ?", (item_id,))
            self._connection.executemany(
                "INSERT OR REPLACE INTO investments VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        investment.id,
                        investment.item_id,
                        investment.name,
                        investment.kind,
                        investment.subtype,
                        str(investment.balance),
                        investment.status,
                        optional_iso(investment.due_date),
                    )
                    for investment in investments
                ],
            )

    def investments(self) -> list[Investment]:
        rows = self._connection.execute("SELECT * FROM investments ORDER BY name, id").fetchall()
        return [
            Investment(
                id=row[0],
                item_id=row[1],
                name=row[2],
                kind=row[3],
                subtype=row[4],
                balance=Decimal(row[5]),
                status=row[6],
                due_date=date.fromisoformat(row[7]) if row[7] else None,
            )
            for row in rows
        ]

    def accounts(self) -> list[Account]:
        rows = self._connection.execute("SELECT * FROM accounts ORDER BY kind DESC, name").fetchall()
        return [
            Account(
                id=row[0],
                item_id=row[1],
                kind=row[2],
                name=row[3],
                number=row[4],
                balance=Decimal(row[5]),
                credit_limit=optional_decimal(row[6]),
                available_limit=optional_decimal(row[7]),
            )
            for row in rows
        ]

    def transactions(self) -> list[Transaction]:
        rows = self._connection.execute(f"SELECT {TRANSACTION_COLUMNS} FROM transactions ORDER BY date, id").fetchall()
        return [
            Transaction(
                id=row[0],
                account_id=row[1],
                date=date.fromisoformat(row[2]),
                description=row[3],
                amount=Decimal(row[4]),
                pluggy_category=row[5],
                operation_type=row[6],
                bill_month=row[7],
                installment_number=row[8],
                total_installments=row[9],
                counterpart=row[10],
                bill_id=row[12],
            )
            for row in rows
        ]

    def bills(self) -> list[Bill]:
        rows = self._connection.execute("SELECT * FROM bills ORDER BY due_date").fetchall()
        return [
            Bill(
                id=row[0],
                account_id=row[1],
                due_date=date.fromisoformat(row[2]),
                closing_date=date.fromisoformat(row[3]) if row[3] else None,
                total=Decimal(row[4]),
                paid=Decimal(row[5]),
            )
            for row in rows
        ]

    def set_meta(self, key: str, value: str) -> None:
        with self._connection:
            self._connection.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (key, value))

    def get_meta(self, key: str) -> str | None:
        row = self._connection.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None
