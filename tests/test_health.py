from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from financas_sync.config import secret_expiry
from financas_sync.domain import Account, BankItem
from financas_sync.health import check_health

NOW = datetime(2026, 11, 27, 12, 0)
NUBANK = Account(id="nu", item_id="item-nu", kind="BANK", name="Nu Pagamentos", number="1", balance=Decimal("10"))
NUBANK_CARD = Account(id="nu-card", item_id="item-nu", kind="CREDIT", name="gold", number="1111", balance=Decimal("0"))


def bank(status: str = "UPDATED", execution: str = "SUCCESS", updated: datetime | None = None, consent: date | None = None) -> BankItem:
    return BankItem(
        "item-nu",
        "MeuPluggy",
        status,
        execution,
        updated or datetime(2026, 11, 27, 8, 0),
        consent or date(2027, 11, 26),
    )


def nickname(account: Account) -> str:
    return "Nubank" if account.kind == "BANK" else "Nubank Gold"


def warnings_for(item: BankItem, secret: date | None = date(2027, 5, 25)) -> tuple[str, ...]:
    return check_health([item], [NUBANK_CARD, NUBANK], nickname, NOW, secret).warnings


def test_should_name_each_bank_by_its_account_and_raise_no_warning_when_healthy() -> None:
    health = check_health([bank()], [NUBANK_CARD, NUBANK], nickname, NOW, date(2027, 5, 25))

    assert [entry.name for entry in health.banks] == ["Nubank"]
    assert health.warnings == ()


def test_should_warn_about_a_broken_connection() -> None:
    assert warnings_for(bank(status="LOGIN_ERROR")) == ("Nubank: conexão com problema (LOGIN_ERROR). Reconecte no Meu Pluggy.",)


def test_should_warn_when_the_bank_data_is_older_than_two_days() -> None:
    (warning,) = warnings_for(bank(updated=datetime(2026, 11, 25, 8, 0)))

    assert warning.startswith("Nubank: dados sem atualizar há 52h")


def test_should_warn_a_month_before_the_consent_expires() -> None:
    (warning,) = warnings_for(bank(consent=date(2026, 12, 20)))

    assert "consentimento vence em 2026-12-20 (23 dias)" in warning


def test_should_warn_a_month_before_the_client_secret_expires() -> None:
    (warning,) = warnings_for(bank(), secret=date(2026, 12, 10))

    assert "Client Secret do Pluggy vence em 2026-12-10 (13 dias)" in warning


def test_should_read_the_secret_expiry_from_the_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("PLUGGY_SECRET_EXPIRES_AT=2027-05-25\n", encoding="utf-8")

    assert secret_expiry(env_file, {}) == date(2027, 5, 25)
    assert secret_expiry(tmp_path / "nao-existe", {}) is None
