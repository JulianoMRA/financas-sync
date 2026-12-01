from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from financas_sync.domain import Transaction, account_from_json, bill_from_json, local_date, transaction_from_json
from financas_sync.models import AccountData, ItemData
from financas_sync.store import Store
from financas_sync.sync import ingest, sync_window


def make_transaction(transaction_id: str, day: date, amount: str = "10.00") -> Transaction:
    return Transaction(id=transaction_id, account_id="acc-1", date=day, description="Teste", amount=Decimal(amount))


def test_should_convert_utc_timestamp_to_fortaleza_date() -> None:
    assert local_date("2026-11-26T02:30:00.000Z") == date(2026, 11, 25)
    assert local_date("2026-11-25T03:00:00.000Z") == date(2026, 11, 25)


def test_should_normalize_card_transaction_with_installment_and_bill_month() -> None:
    raw = {
        "id": "tx-1",
        "accountId": "card-1",
        "date": "2026-11-07T13:47:54.000Z",
        "description": "AMAZON",
        "amount": 11.4,
        "category": "Bookstore",
        "operationType": "PAGAMENTO",
        "type": "DEBIT",
        "creditCardMetadata": {"billForecastDate": "2027-01", "installmentNumber": 3, "totalInstallments": 4},
    }

    transaction = transaction_from_json(raw)

    assert transaction.amount == Decimal("11.40")
    assert transaction.bill_month == "2027-01"
    assert (transaction.installment_number, transaction.total_installments) == (3, 4)
    assert transaction.bill_id is None


def test_should_keep_the_bill_a_posted_card_transaction_belongs_to() -> None:
    raw = {
        "id": "tx-1",
        "accountId": "card-1",
        "date": "2026-11-07T13:47:54.000Z",
        "amount": 11.4,
        "creditCardMetadata": {"billForecastDate": "2026-11", "billId": "bill-9"},
    }

    assert transaction_from_json(raw).bill_id == "bill-9"


def test_should_take_amount_in_reais_when_purchase_is_in_foreign_currency() -> None:
    raw = {
        "id": "tx-usd",
        "accountId": "card-1",
        "date": "2026-11-27T13:50:24.001Z",
        "description": "Anthropic* Claude Sub",
        "amount": 81.14,
        "amountInAccountCurrency": 487,
        "currencyCode": "USD",
        "type": "DEBIT",
    }

    assert transaction_from_json(raw).amount == Decimal("487.00")


def test_should_keep_amount_when_transaction_is_already_in_reais() -> None:
    raw = {
        "id": "tx-brl",
        "accountId": "card-1",
        "date": "2026-11-28T08:31:13.067Z",
        "description": "IOF de compra internacional",
        "amount": 17.04,
        "amountInAccountCurrency": None,
        "currencyCode": "BRL",
        "type": "DEBIT",
    }

    assert transaction_from_json(raw).amount == Decimal("17.04")


def test_should_take_receiver_name_as_counterpart_of_outgoing_pix() -> None:
    raw = {
        "id": "tx-2",
        "accountId": "acc-1",
        "date": "2026-11-26T12:00:00.000Z",
        "amount": -170.23,
        "type": "DEBIT",
        "paymentData": {"receiver": {"name": "ANA PEREIRA SOUZA"}, "payer": {"name": "TITULAR"}},
    }

    assert transaction_from_json(raw).counterpart == "ANA PEREIRA SOUZA"


def test_should_sum_bill_payments_and_expose_remaining_and_overpaid() -> None:
    bill = bill_from_json(
        {
            "id": "bill-1",
            "dueDate": "2026-12-01T00:00:00.000Z",
            "billClosingDate": "2026-11-23T00:00:00.000Z",
            "totalAmount": 3158.92,
            "payments": [{"amount": 709.28}],
        },
        "card-1",
    )

    assert bill.remaining == Decimal("2449.64")
    assert bill.overpaid == Decimal("0.00")


def test_should_keep_transaction_key_stable_for_same_content() -> None:
    first = make_transaction("tx-a", date(2026, 11, 1))
    second = make_transaction("tx-b", date(2026, 11, 1))

    assert first.key == second.key
    assert len(first.key) == 8


def test_should_rewrite_only_the_synced_window_of_an_account(tmp_path: Path) -> None:
    store = Store(tmp_path / "test.db")
    store.replace_transactions(
        "acc-1",
        date(2026, 10, 1),
        date(2026, 11, 30),
        [make_transaction("old", date(2026, 10, 5)), make_transaction("pending", date(2026, 11, 20))],
    )

    store.replace_transactions("acc-1", date(2026, 11, 1), date(2026, 11, 30), [make_transaction("posted", date(2026, 11, 20))])

    assert [transaction.id for transaction in store.transactions()] == ["old", "posted"]
    store.close()


def test_should_round_trip_accounts_bills_and_meta(tmp_path: Path) -> None:
    store = Store(tmp_path / "test.db")
    account = account_from_json(
        {"id": "card-1", "type": "CREDIT", "name": "GOLD", "number": "2222", "balance": 4808.31, "creditData": {"creditLimit": 5560, "availableCreditLimit": 751.69}}
    )
    bill = bill_from_json({"id": "bill-1", "dueDate": "2026-12-01", "totalAmount": 100, "payments": []}, "card-1")

    store.save_accounts([account])
    store.replace_bills("card-1", [bill])
    store.set_meta("last_sync", "2026-11-26")

    assert store.accounts() == [account]
    assert store.bills() == [bill]
    assert store.get_meta("last_sync") == "2026-11-26"
    store.close()


def test_should_sync_a_full_year_first_and_overlap_afterwards() -> None:
    today = date(2026, 11, 26)

    assert sync_window(today, None) == (date(2025, 11, 26), today)
    assert sync_window(today, date(2026, 11, 20)) == (date(2026, 10, 16), today)


def test_should_ingest_accounts_transactions_and_card_bills(tmp_path: Path) -> None:
    store = Store(tmp_path / "test.db")
    item = ItemData(
        item={"id": "item-1"},
        accounts=[
            AccountData(
                account={"id": "card-1", "type": "CREDIT", "name": "GOLD", "number": "1111", "balance": 10},
                transactions=[{"id": "tx-1", "accountId": "card-1", "date": "2026-11-10T03:00:00.000Z", "amount": 10}],
                bills=[{"id": "bill-1", "dueDate": "2026-11-22", "totalAmount": 50, "payments": [{"amount": 50}]}],
            )
        ],
    )

    count = ingest(store, [item], date(2026, 11, 1), date(2026, 11, 26))

    assert count == 1
    assert [account.id for account in store.accounts()] == ["card-1"]
    assert [bill.id for bill in store.bills()] == ["bill-1"]
    store.close()


def test_should_record_the_oldest_bank_refresh_time(tmp_path: Path) -> None:
    store = Store(tmp_path / "test.db")
    items = [
        ItemData(item={"id": "a", "lastUpdatedAt": "2026-11-26T23:29:44.942Z"}),
        ItemData(item={"id": "b", "lastUpdatedAt": "2026-11-26T10:00:00.000Z"}),
    ]

    ingest(store, items, date(2026, 11, 1), date(2026, 11, 26))

    assert store.get_meta("bank_data_at") == "2026-11-26T07:00"
    store.close()


def test_should_give_each_installment_of_a_purchase_its_own_key() -> None:
    first = replace(make_transaction("tx-a", date(2026, 10, 27)), installment_number=1, total_installments=12)
    second = replace(make_transaction("tx-b", date(2026, 10, 27)), installment_number=2, total_installments=12)

    assert first.key != second.key
