from datetime import date
from decimal import Decimal

from financas_sync.domain import Account, Bill, Transaction
from financas_sync.installments import (
    InferredInstallment,
    inferred_planned,
    inference_warning,
    missing_installments,
    with_inferred_installments,
)
from financas_sync.planning import CardConfig, Planned, Planning

CARD = "card"
NUBANK = CardConfig("1111", "Cartao principal", due_day=22, closing_day=15)
INTER = CardConfig("2222", "Cartao antigo", due_day=1, closing_day=24, legacy=True)


def installment(
    number: int,
    total: int,
    bill_month: str,
    amount: str = "75.81",
    description: str = "EC CURSOS ONLINE",
    on: date = date(2026, 10, 27),
    account: str = CARD,
    suffix: str = "",
) -> Transaction:
    return Transaction(
        id=f"{description}-{number}-{bill_month}-{amount}{suffix}",
        account_id=account,
        date=on,
        description=f"{description} {number}/{total}",
        amount=Decimal(amount),
        bill_month=bill_month,
        installment_number=number,
        total_installments=total,
    )


def credit(amount: str, on: date, description: str = "Estorno de compra") -> Transaction:
    return Transaction(id=f"credit-{amount}-{on}", account_id=CARD, date=on, description=description, amount=Decimal(amount))


def months(items: list[InferredInstallment]) -> list[str]:
    return [item.bill_month for item in items]


def test_should_infer_remaining_installments_when_bank_sends_only_the_first() -> None:
    inferred = missing_installments([installment(1, 12, "2026-11")], {CARD: "2026-11"})
    assert [item.number for item in inferred] == list(range(2, 13))
    assert months(inferred)[:2] == ["2026-12", "2027-01"] and months(inferred)[-1] == "2027-10"
    assert {item.amount for item in inferred} == {Decimal("75.81")}
    assert inferred[0].purchase == "EC CURSOS ONLINE"


def test_should_not_infer_when_future_installments_are_already_there() -> None:
    transactions = [installment(1, 3, "2026-11"), installment(2, 3, "2026-12"), installment(3, 3, "2027-01")]
    assert missing_installments(transactions, {CARD: "2026-11"}) == []


def test_should_not_infer_when_purchase_was_anticipated() -> None:
    transactions = [installment(number, 8, "2026-12", "29.91", "MP *LOJA") for number in range(3, 9)]
    assert missing_installments(transactions, {CARD: "2026-11"}) == []


def test_should_infer_once_for_each_copy_of_identical_purchases() -> None:
    transactions = [installment(1, 12, "2026-12", "25.93", "PG *CLUBE", suffix="a"), installment(1, 12, "2026-12", "25.93", "PG *CLUBE", suffix="b")]
    inferred = missing_installments(transactions, {CARD: "2026-11"})
    assert len(inferred) == 22
    assert months(inferred).count("2027-01") == 2


def test_should_skip_purchase_refunded_after_the_last_installment_seen() -> None:
    transactions = [installment(1, 12, "2026-12", "39.90", "APP *ASSINATURA", date(2026, 11, 25)), credit("-39.90", date(2026, 11, 27))]
    assert missing_installments(transactions, {CARD: "2026-11"}) == []


def test_should_ignore_anticipation_discounts_when_looking_for_refunds() -> None:
    transactions = [installment(1, 2, "2026-12", "4.78", "LOJA", date(2026, 11, 20)), credit("-4.78", date(2026, 11, 25), "Desconto de antecipação")]
    assert months(missing_installments(transactions, {CARD: "2026-11"})) == ["2027-01"]


def test_should_only_infer_installments_after_the_last_closed_bill() -> None:
    old = installment(7, 12, "2026-05", "180.00", "LOJA ANTIGA")
    recent = installment(10, 12, "2026-10", "50.00", "LOJA RECENTE")
    inferred = missing_installments([old, recent], {CARD: "2026-11"})
    assert [(item.purchase, item.number, item.bill_month) for item in inferred] == [("LOJA RECENTE", 12, "2026-12")]


def test_should_treat_a_purchase_as_done_when_its_last_installment_is_in_the_latest_bill_even_with_another_amount() -> None:
    transactions = [installment(1, 2, "2026-11", "12.24", "JUROS PARCELADO"), installment(2, 2, "2026-11", "6.51", "juros parcelado")]
    assert missing_installments(transactions, {CARD: "2026-10"}) == []


def test_should_not_infer_an_installment_the_bank_sent_under_another_description() -> None:
    transactions = [
        installment(3, 5, "2026-12", "100.53", "Parcelamento de Compra"),
        installment(4, 5, "2026-12", "100.53", 'Parcelamento de Compra "Farmacia Central"'),
        installment(5, 5, "2026-12", "100.53", 'Parcelamento de Compra "Farmacia Central"'),
    ]
    assert missing_installments(transactions, {CARD: "2026-11"}) == []


def test_should_not_infer_credits_paid_in_installments() -> None:
    assert missing_installments([installment(1, 3, "2026-11", "-115.00", "MP LOJA")], {CARD: "2026-10"}) == []


def test_should_date_each_inferred_installment_inside_its_own_bill() -> None:
    nubank = InferredInstallment(CARD, "PG *CLUBE", 2, 12, Decimal("25.93"), "2027-01")
    inter = InferredInstallment(CARD, "EC CURSOS ONLINE", 2, 12, Decimal("75.81"), "2026-12")
    [first] = inferred_planned([nubank], {CARD: NUBANK}, date(2026, 12, 1))
    [second] = inferred_planned([inter], {CARD: INTER}, date(2026, 12, 1))
    assert first == Planned("PG *CLUBE 2/12 (parcela deduzida)", Decimal("25.93"), date(2026, 12, 16), None, "Cartao principal")
    assert second.on == date(2026, 12, 1)
    assert second.card == "Cartao antigo"


def test_should_count_legacy_card_installments_in_the_month_their_bill_closes() -> None:
    later = InferredInstallment(CARD, "EC CURSOS ONLINE", 3, 12, Decimal("75.81"), "2027-01")
    [planned] = inferred_planned([later], {CARD: INTER}, date(2026, 12, 1))
    assert planned.on == date(2027, 1, 1)


def test_should_count_regular_card_installments_when_the_bank_posts_them() -> None:
    later = InferredInstallment(CARD, "PG *CLUBE", 3, 12, Decimal("25.86"), "2027-02")
    [planned] = inferred_planned([later], {CARD: NUBANK}, date(2026, 12, 1))
    assert planned.on == date(2027, 1, 16)


def test_should_add_inferred_installments_to_the_plan_of_known_cards_only() -> None:
    known = Account(id=CARD, item_id="item", kind="CREDIT", name="GOLD", number="2222", balance=Decimal("0"))
    unknown = Account(id="other", item_id="item", kind="CREDIT", name="OUTRO", number="9999", balance=Decimal("0"))
    bills = [Bill(id="b", account_id=CARD, due_date=date(2026, 12, 1), closing_date=date(2026, 11, 24), total=Decimal("1"), paid=Decimal("1"))]
    transactions = [installment(1, 3, "2026-11"), installment(1, 3, "2026-11", account="other", description="OUTRA LOJA")]
    planning = Planning(planned=(Planned("Passagens", Decimal("360.00"), date(2026, 12, 8)),), cards=(INTER,))
    result = with_inferred_installments(planning, [known, unknown], transactions, bills, date(2026, 12, 1))
    assert [item.name for item in result.planned] == [
        "Passagens",
        "EC CURSOS ONLINE 2/3 (parcela deduzida)",
        "EC CURSOS ONLINE 3/3 (parcela deduzida)",
    ]


def test_should_explain_which_purchases_had_installments_inferred() -> None:
    inferred = missing_installments(
        [installment(1, 12, "2026-11"), installment(1, 3, "2026-12", "10.00", "PG *CLUBE", suffix="a"), installment(1, 3, "2026-12", "10.00", "PG *CLUBE", suffix="b")],
        {CARD: "2026-11"},
    )
    assert inference_warning(inferred) == (
        "Parcelas deduzidas (o banco não mandou as futuras): EC CURSOS ONLINE, 2 a 12/12; "
        "PG *CLUBE, 2 a 3/3 (2 compras). Elas entram como esperado nas faturas."
    )
    assert inference_warning([]) is None
