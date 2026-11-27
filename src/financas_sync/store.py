import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path

from financas_sync.domain import Account, Bill, Transaction

SCHEMA = """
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
"""


def optional_decimal(value: str | None) -> Decimal | None:
    return Decimal(value) if value is not None else None


def optional_text(value: Decimal | None) -> str | None:
    return str(value) if value is not None else None


class Store:
    def __init__(self, path: Path) -> None:
        self._connection = sqlite3.connect(path)
        self._connection.executescript(SCHEMA)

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
        self, account_id: str, date_from: date, date_to: date, transactions: list[Transaction]
    ) -> None:
        # Pending transactions may change id when they post, so the whole window is rewritten.
        with self._connection:
            self._connection.execute(
                "DELETE FROM transactions WHERE account_id = ? AND date BETWEEN ? AND ?",
                (account_id, date_from.isoformat(), date_to.isoformat()),
            )
            self._connection.executemany(
                "INSERT OR REPLACE INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
                    )
                    for transaction in transactions
                ],
            )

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
        rows = self._connection.execute("SELECT * FROM transactions ORDER BY date, id").fetchall()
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
