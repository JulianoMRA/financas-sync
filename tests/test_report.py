from datetime import date

from financas_sync.models import AccountData, InvestmentData, ItemData
from financas_sync.report import format_brl, render_report, summarize

PERIOD = (date(2026, 11, 1), date(2026, 11, 30))


def make_item(**overrides: object) -> ItemData:
    defaults: dict[str, object] = {"item": {"id": "item-1", "consentExpiresAt": "2027-11-26T00:00:00.000Z"}}
    return ItemData(**{**defaults, **overrides})  # type: ignore[arg-type]


def test_should_format_brl_with_thousand_separator_and_decimal_comma() -> None:
    assert format_brl(1234.5) == "R$ 1.234,50"


def test_should_format_negative_brl_with_leading_sign() -> None:
    assert format_brl(-212.45) == "-R$ 212,45"


def test_should_summarize_accounts_cards_investments_and_transactions() -> None:
    items = [
        make_item(
            accounts=[
                AccountData(account={"type": "BANK"}, transactions=[{"id": "tx-1"}]),
                AccountData(account={"type": "CREDIT"}, transactions=[{"id": "tx-2"}, {"id": "tx-3"}]),
                AccountData(account={"type": "CREDIT"}),
            ],
            investments=[InvestmentData(investment={"balance": 150.5}), InvestmentData(investment={"balance": 0})],
        )
    ]

    assert summarize(items) == "1 conta, 2 cartões, 2 investimentos (R$ 150,50), 0 empréstimos, 3 transações"


def test_should_title_item_with_bank_account_name_and_show_consent_expiry() -> None:
    item = make_item(accounts=[AccountData(account={"name": "BANCO INTER", "type": "BANK", "balance": 0})])

    report = render_report(*PERIOD, [item])

    assert "## BANCO INTER" in report
    assert "- Consentimento Open Finance até: 2027-11-26" in report


def test_should_warn_when_consent_expires_within_30_days() -> None:
    item = make_item(
        item={"id": "item-1", "consentExpiresAt": "2026-12-15T00:00:00.000Z"},
        accounts=[AccountData(account={"name": "BB", "type": "BANK", "balance": 0})],
    )

    report = render_report(*PERIOD, [item])

    assert "- Consentimento Open Finance até: 2026-12-15 (**renovar**)" in report


def test_should_render_bank_account_with_transactions_sorted_by_date() -> None:
    account = AccountData(
        account={"name": "Conta Inter", "type": "BANK", "subtype": "CHECKING_ACCOUNT", "balance": 1183.17},
        transactions=[
            {"date": "2026-11-26T00:00:00.000Z", "description": "Pix Bloquinho", "category": "Leisure", "type": "DEBIT", "amount": -170.23},
            {"date": "2026-11-11T00:00:00.000Z", "description": "Pix Cliente", "category": "Transfer", "type": "CREDIT", "amount": 2800.0},
        ],
    )

    report = render_report(*PERIOD, [make_item(accounts=[account])])

    assert "### Conta Inter (BANK / CHECKING_ACCOUNT)" in report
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
        bills=[{"dueDate": "2026-12-22T00:00:00.000Z", "billClosingDate": "2026-12-15T00:00:00.000Z", "totalAmount": 295.22}],
    )

    report = render_report(*PERIOD, [make_item(accounts=[account])])

    assert "- Limite disponível: R$ 1.500,00" in report
    assert "- Fechamento: 2026-12-15 · Vencimento: 2026-12-22" in report
    assert "| 2026-12-22 | 2026-12-15 | R$ 295,22 |" in report
    assert "Sem transações no período." in report


def test_should_render_foreign_purchase_in_reais() -> None:
    account = AccountData(
        account={"name": "Nubank", "type": "CREDIT", "subtype": "CREDIT_CARD", "balance": 487.0},
        transactions=[
            {
                "date": "2026-11-27T13:50:24.001Z",
                "description": "Anthropic* Claude Sub",
                "category": "Software",
                "type": "DEBIT",
                "amount": 81.14,
                "amountInAccountCurrency": 487,
                "currencyCode": "USD",
            },
        ],
    )

    report = render_report(*PERIOD, [make_item(accounts=[account])])

    assert "| 2026-11-27 | Anthropic* Claude Sub | Software | DEBIT | R$ 487,00 |" in report


def test_should_list_only_funded_investments_and_count_empty_ones() -> None:
    investments = [
        InvestmentData(
            investment={"name": "Caixinha Viagem", "type": "FIXED_INCOME", "subtype": "CDB", "balance": 320.0, "status": "ACTIVE", "rate": 100, "rateType": "CDI"}
        ),
        InvestmentData(investment={"name": "CDB antigo", "type": "FIXED_INCOME", "subtype": "CDB", "balance": 0}),
    ]

    report = render_report(*PERIOD, [make_item(investments=investments)])

    assert "### Investimentos" in report
    assert "| Caixinha Viagem | FIXED_INCOME / CDB | R$ 320,00 | 100% CDI | ACTIVE |" in report
    assert "CDB antigo" not in report
    assert "1 investimento zerado (omitido)." in report


def test_should_render_investment_movements_in_period() -> None:
    investments = [
        InvestmentData(
            investment={"name": "Caixinha", "type": "FIXED_INCOME", "subtype": "CDB", "balance": 0},
            transactions=[{"date": "2026-11-25T00:00:00.000Z", "type": "SELL", "movementType": "DEBIT", "amount": 700.24}],
        )
    ]

    report = render_report(*PERIOD, [make_item(investments=investments)])

    assert "#### Movimentações no período" in report
    assert "| 2026-11-25 | Caixinha | SELL | DEBIT | R$ 700,24 |" in report


def test_should_render_loans_when_present() -> None:
    loan = {
        "productName": "Crédito pessoal",
        "contractAmount": 1000.0,
        "installments": {"totalNumberOfInstallments": 10, "paidInstallments": 3},
        "payments": {"contractOutstandingBalance": 700.0},
    }

    report = render_report(*PERIOD, [make_item(loans=[loan])])

    assert "### Empréstimos" in report
    assert "| Crédito pessoal | R$ 1.000,00 | 3/10 | R$ 700,00 |" in report


def test_should_escape_pipes_in_descriptions() -> None:
    account = AccountData(
        account={"name": "BB", "type": "BANK", "subtype": "CHECKING_ACCOUNT", "balance": 0},
        transactions=[{"date": "2026-11-27T00:00:00.000Z", "description": "BOLSA | ESTAGIO", "type": "CREDIT", "amount": 1300}],
    )

    report = render_report(*PERIOD, [make_item(accounts=[account])])

    assert "BOLSA \\| ESTAGIO" in report
