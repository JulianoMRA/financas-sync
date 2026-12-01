from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime

from financas_sync.domain import Account, BankItem

HEALTHY_STATUSES = {"UPDATED"}
HEALTHY_EXECUTIONS = {"SUCCESS", "PARTIAL_SUCCESS"}
STALE_HOURS = 48
EXPIRY_WARNING_DAYS = 30


@dataclass(frozen=True)
class BankHealth:
    name: str
    status: str
    execution_status: str
    data_at: datetime | None
    consent_expires_at: date | None


@dataclass(frozen=True)
class Health:
    banks: tuple[BankHealth, ...] = field(default_factory=tuple)
    secret_expires_at: date | None = None
    warnings: tuple[str, ...] = field(default_factory=tuple)


def bank_name(item: BankItem, accounts: list[Account], nickname: Callable[[Account], str]) -> str:
    own = [account for account in accounts if account.item_id == item.id]
    # The checking account names the bank better than its cards.
    main = next((account for account in own if not account.is_card), own[0] if own else None)
    return nickname(main) if main else item.connector


def expiry_warning(label: str, expires: date | None, today: date) -> str | None:
    if expires is None:
        return None
    days = (expires - today).days
    if days > EXPIRY_WARNING_DAYS:
        return None
    return f"{label} vence em {expires.isoformat()} ({days} dias)."


def bank_warnings(entry: BankHealth, now: datetime) -> list[str]:
    warnings: list[str] = []
    if entry.status not in HEALTHY_STATUSES or entry.execution_status not in HEALTHY_EXECUTIONS:
        problem = entry.status if entry.status not in HEALTHY_STATUSES else entry.execution_status
        warnings.append(f"{entry.name}: conexão com problema ({problem}). Reconecte no Meu Pluggy.")
    if entry.data_at is not None:
        hours = int((now - entry.data_at).total_seconds() // 3600)
        if hours > STALE_HOURS:
            warnings.append(f"{entry.name}: dados sem atualizar há {hours}h (o Meu Pluggy atualiza a cada 24h).")
    consent = expiry_warning(f"{entry.name}: consentimento", entry.consent_expires_at, now.date())
    if consent:
        warnings.append(consent + " Renove no Meu Pluggy.")
    return warnings


def check_health(
    items: list[BankItem],
    accounts: list[Account],
    nickname: Callable[[Account], str],
    now: datetime,
    secret_expires_at: date | None,
) -> Health:
    banks = tuple(
        BankHealth(bank_name(item, accounts, nickname), item.status, item.execution_status, item.last_updated_at, item.consent_expires_at)
        for item in items
    )
    warnings = [warning for entry in banks for warning in bank_warnings(entry, now)]
    secret = expiry_warning("Client Secret do Pluggy", secret_expires_at, now.date())
    if secret:
        warnings.append(secret + " Gere outro no dashboard e atualize o .env.")
    return Health(banks, secret_expires_at, tuple(warnings))
