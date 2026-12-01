import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

JsonObject = dict[str, Any]
CENT = Decimal("0.01")
LOCAL_TIMEZONE = timezone(timedelta(hours=-3))
MONTH_ABBREVIATIONS = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]


def month_label(month: str) -> str:
    year, number = month.split("-")
    return f"{MONTH_ABBREVIATIONS[int(number) - 1]}/{year}"


def money(value: float | int | str | Decimal | None) -> Decimal:
    if value is None:
        return Decimal("0.00")
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def local_datetime(timestamp: str) -> datetime:
    parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        return parsed
    return parsed.astimezone(LOCAL_TIMEZONE).replace(tzinfo=None)


def local_date(timestamp: str) -> date:
    return local_datetime(timestamp).date()


@dataclass(frozen=True)
class Account:
    id: str
    item_id: str
    kind: str
    name: str
    number: str
    balance: Decimal
    credit_limit: Decimal | None = None
    available_limit: Decimal | None = None

    @property
    def is_card(self) -> bool:
        return self.kind == "CREDIT"


@dataclass(frozen=True)
class Transaction:
    id: str
    account_id: str
    date: date
    description: str
    amount: Decimal
    pluggy_category: str | None = None
    operation_type: str | None = None
    bill_month: str | None = None
    installment_number: int | None = None
    total_installments: int | None = None
    counterpart: str | None = None
    # The bill a posted card transaction belongs to; billForecastDate is not reliable once a bill closes.
    bill_id: str | None = None

    @property
    def key(self) -> str:
        source = f"{self.account_id}|{self.date.isoformat()}|{self.amount}|{self.description.strip().lower()}"
        if self.installment_number is not None:
            source += f"|{self.installment_number}"
        return hashlib.sha1(source.encode("utf-8")).hexdigest()[:8]

    @property
    def searchable_text(self) -> str:
        return f"{self.description} {self.counterpart or ''}"


@dataclass(frozen=True)
class Bill:
    id: str
    account_id: str
    due_date: date
    closing_date: date | None
    total: Decimal
    paid: Decimal

    @property
    def remaining(self) -> Decimal:
        return max(self.total - self.paid, Decimal("0.00"))

    @property
    def overpaid(self) -> Decimal:
        return max(self.paid - self.total, Decimal("0.00"))


def account_from_json(raw: JsonObject) -> Account:
    credit = raw.get("creditData") or {}
    return Account(
        id=raw["id"],
        item_id=raw.get("itemId", ""),
        kind=raw.get("type", ""),
        name=raw.get("name", ""),
        number=str(raw.get("number") or ""),
        balance=money(raw.get("balance")),
        credit_limit=money(credit["creditLimit"]) if credit.get("creditLimit") is not None else None,
        available_limit=money(credit["availableCreditLimit"]) if credit.get("availableCreditLimit") is not None else None,
    )


def amount_in_account_currency(raw: JsonObject) -> float | int | None:
    # Pluggy sends "amount" in the purchase currency; for foreign purchases the value in reais comes separately.
    converted = raw.get("amountInAccountCurrency")
    return raw.get("amount") if converted is None else converted


def transaction_from_json(raw: JsonObject) -> Transaction:
    card = raw.get("creditCardMetadata") or {}
    return Transaction(
        id=raw["id"],
        account_id=raw["accountId"],
        date=local_date(raw["date"]),
        description=raw.get("description") or "",
        amount=money(amount_in_account_currency(raw)),
        pluggy_category=raw.get("category"),
        operation_type=raw.get("operationType"),
        bill_month=card.get("billForecastDate"),
        installment_number=card.get("installmentNumber"),
        total_installments=card.get("totalInstallments"),
        counterpart=counterpart_name(raw),
        bill_id=card.get("billId"),
    )


def counterpart_name(raw: JsonObject) -> str | None:
    payment = raw.get("paymentData") or {}
    side = "receiver" if raw.get("type") == "DEBIT" else "payer"
    return (payment.get(side) or {}).get("name")


def bill_from_json(raw: JsonObject, account_id: str) -> Bill:
    closing = raw.get("billClosingDate")
    return Bill(
        id=raw["id"],
        account_id=account_id,
        due_date=local_date_from_day(raw["dueDate"]),
        closing_date=local_date_from_day(closing) if closing else None,
        total=money(raw.get("totalAmount")),
        paid=sum((money(payment.get("amount")) for payment in raw.get("payments") or []), Decimal("0.00")),
    )


def local_date_from_day(timestamp: str) -> date:
    return date.fromisoformat(timestamp[:10])


@dataclass(frozen=True)
class BankItem:
    """One bank connection on Pluggy: its health and how long the consent lasts."""

    id: str
    connector: str
    status: str
    execution_status: str
    last_updated_at: datetime | None
    consent_expires_at: date | None


@dataclass(frozen=True)
class Investment:
    id: str
    item_id: str
    name: str
    kind: str
    subtype: str
    balance: Decimal
    status: str
    due_date: date | None = None


def item_from_json(raw: JsonObject) -> BankItem:
    updated = raw.get("lastUpdatedAt")
    consent = raw.get("consentExpiresAt")
    return BankItem(
        id=raw["id"],
        connector=(raw.get("connector") or {}).get("name", ""),
        status=raw.get("status") or "",
        execution_status=raw.get("executionStatus") or "",
        last_updated_at=local_datetime(updated).replace(second=0, microsecond=0) if updated else None,
        consent_expires_at=local_date(consent) if consent else None,
    )


def investment_from_json(raw: JsonObject) -> Investment:
    due = raw.get("dueDate")
    return Investment(
        id=raw["id"],
        item_id=raw.get("itemId", ""),
        name=raw.get("name") or "",
        kind=raw.get("type") or "",
        subtype=raw.get("subtype") or "",
        balance=money(raw.get("balance")),
        status=raw.get("status") or "",
        due_date=local_date(due) if due else None,
    )
