from datetime import date

from financas_sync.report import AccountData, format_brl, render_report, summarize


def test_should_count_bank_accounts_and_credit_cards_separately() -> None:
    accounts = [
        AccountData(account={"type": "BANK"}, transactions=[{"id": "tx-1"}]),
        AccountData(account={"type": "CREDIT"}, transactions=[{"id": "tx-2"}, {"id": "tx-3"}]),
        AccountData(account={"type": "CREDIT"}),
    ]

    assert summarize(accounts) == "1 conta, 2 cartões, 3 transações"


def test_should_format_brl_with_thousand_separator_and_decimal_comma() -> None:
    assert format_brl(1234.5) == "R$ 1.234,50"


def test_should_format_negative_brl_with_leading_sign() -> None:
    assert format_brl(-212.45) == "-R$ 212,45"


def test_should_render_bank_account_with_transactions_sorted_by_date() -> None:
    account = AccountData(
        account={"name": "Conta Inter", "type": "BANK", "subtype": "CHECKING_ACCOUNT", "balance": 1183.17},
        transactions=[
            {"date": "2026-11-26T00:00:00.000Z", "description": "Pix Bloquinho", "category": "Leisure", "type": "DEBIT", "amount": -170.23},
            {"date": "2026-11-11T00:00:00.000Z", "description": "Pix Cliente", "category": "Transfer", "type": "CREDIT", "amount": 2800.0},
        ],
        bills=[],
    )

    report = render_report(date(2026, 11, 1), date(2026, 11, 30), [account])

    assert "## Conta Inter (BANK / CHECKING_ACCOUNT)" in report
    assert "- Saldo: R$ 1.183,17" in report
    assert report.index("Pix Cliente") < report.index("Pix Bloquinho")
    assert "| 2026-11-26 | Pix Bloquinho | Leisure | DEBIT | -R$ 170,23 |" in report


def test_should_render_credit_card_details_and_bills() -> None:
    account = AccountData(
        account={
            "name": "Nubank",
            "type": "CREDIT",
            "subtype": "CREDIT_CARD",
            "balance": 295.22,
            "creditData": {
                "availableCreditLimit": 1500.0,
                "balanceCloseDate": "2026-12-15T00:00:00.000Z",
                "balanceDueDate": "2026-12-22T00:00:00.000Z",
            },
        },
        transactions=[],
        bills=[{"dueDate": "2026-12-22T00:00:00.000Z", "billClosingDate": "2026-12-15T00:00:00.000Z", "totalAmount": 295.22}],
    )

    report = render_report(date(2026, 11, 1), date(2026, 11, 30), [account])

    assert "- Limite disponível: R$ 1.500,00" in report
    assert "- Fechamento: 2026-12-15 · Vencimento: 2026-12-22" in report
    assert "| 2026-12-22 | 2026-12-15 | R$ 295,22 |" in report
    assert "Sem transações no período." in report


def test_should_escape_pipes_in_descriptions() -> None:
    account = AccountData(
        account={"name": "BB", "type": "BANK", "subtype": "CHECKING_ACCOUNT", "balance": 0},
        transactions=[{"date": "2026-11-27T00:00:00.000Z", "description": "BOLSA | ESTAGIO", "type": "CREDIT", "amount": 1300}],
        bills=[],
    )

    report = render_report(date(2026, 11, 1), date(2026, 11, 30), [account])

    assert "BOLSA \\| ESTAGIO" in report
