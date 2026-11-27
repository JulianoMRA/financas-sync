from datetime import date
from decimal import Decimal
from typing import Any

from financas_sync.categorize import Categorizer, parse_category_config
from financas_sync.domain import Account, Bill, Transaction
from financas_sync.painel import Painel, PainelBuilder, find_cycle, following_cycle
from financas_sync.planning import parse_planning

NUBANK = Account(id="nu", item_id="i1", kind="BANK", name="Nu Pagamentos S.A.", number="1", balance=Decimal("1000.00"))
NUBANK_CARD = Account(id="nu-card", item_id="i1", kind="CREDIT", name="gold", number="1111", balance=Decimal("100.00"))
INTER_CARD = Account(id="inter-card", item_id="i2", kind="CREDIT", name="GOLD", number="2222", balance=Decimal("300.00"))

BASE_PLANNING: dict[str, Any] = {
    "ciclo": {"dia_previsto": 28},
    "entrada": [
        {"nome": "Bolsa", "valor": 1300, "padrao": "BOLSA ESTAGIO", "inicia_ciclo": True},
        {"nome": "Mesada", "valor": 550, "dia": 20, "padrao": "JOSE SILVA"},
    ],
    "saida": [{"nome": "Gasolina", "valor": 150, "dia": 28}],
    "assinatura": [
        {"nome": "iCloud", "valor": 66.90, "cartao": "Nubank Gold", "padrao": "APPLE"},
        {"nome": "YouTube", "valor": 26.90, "cartao": "Inter Gold", "padrao": "YOUTUBE"},
    ],
    "reserva": [{"de": "2027-01", "valor": 200}],
    "cartao": [
        {"numero": "1111", "apelido": "Nubank Gold", "vencimento": 22, "fechamento": 15},
        {"numero": "2222", "apelido": "Inter Gold", "vencimento": 1, "fechamento": 24, "legado": True},
    ],
    "apelidos": {"Nu Pagamentos": "Nubank"},
}

CATEGORIES = parse_category_config(
    {
        "variaveis": ["Alimentação", "Lazer"],
        "pluggy": {"Food delivery": "Alimentação", "Digital services": "Assinaturas"},
        "regra": [{"padrao": "ANA PEREIRA", "categoria": "revisar"}],
    }
)


def tx(tx_id: str, account: Account, day: date, amount: str, description: str, **extra: Any) -> Transaction:
    return Transaction(id=tx_id, account_id=account.id, date=day, description=description, amount=Decimal(amount), **extra)


BASE_TRANSACTIONS = [
    tx("bolsa", NUBANK, date(2026, 11, 29), "1300.00", "Pix recebido BOLSA ESTAGIO"),
    tx("ifood", NUBANK_CARD, date(2026, 12, 5), "100.00", "iFood", pluggy_category="Food delivery", bill_month="2027-01"),
    tx("icloud", NUBANK_CARD, date(2026, 12, 1), "66.90", "APPLE.COM/BILL", pluggy_category="Digital services", bill_month="2027-01"),
    tx("ana", NUBANK, date(2026, 12, 6), "-40.00", "Pix enviado", counterpart="ANA PEREIRA SOUZA"),
    tx("inter-parcela", INTER_CARD, date(2026, 8, 1), "300.00", "GPU 6/10", bill_month="2026-12"),
]

INTER_CLOSED = Bill(id="b1", account_id="inter-card", due_date=date(2026, 12, 1), closing_date=date(2026, 11, 23), total=Decimal("500"), paid=Decimal("500"))


def build(today: date, planning_overrides: dict[str, Any] | None = None, transactions: list[Transaction] | None = None) -> Painel:
    planning = parse_planning({**BASE_PLANNING, **(planning_overrides or {})})
    return PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        transactions if transactions is not None else BASE_TRANSACTIONS,
        [INTER_CLOSED],
        planning,
        Categorizer(CATEGORIES, []),
        today,
    ).build()


def test_should_start_cycle_on_detected_income_and_end_before_next_expected_day() -> None:
    cycle = find_cycle(date(2026, 12, 10), [date(2026, 11, 29), date(2026, 10, 30)], 28)

    assert (cycle.start, cycle.end, cycle.label, cycle.detected) == (date(2026, 11, 29), date(2026, 12, 27), "2026-12", True)


def test_should_fall_back_to_expected_day_when_income_is_not_found() -> None:
    cycle = find_cycle(date(2026, 11, 26), [], 28)

    assert (cycle.start, cycle.end, cycle.label, cycle.detected) == (date(2026, 10, 28), date(2026, 11, 27), "2026-11", False)


def test_should_keep_cycle_open_while_the_income_is_late() -> None:
    cycle = find_cycle(date(2026, 11, 29), [date(2026, 10, 30)], 28)

    assert (cycle.start, cycle.end) == (date(2026, 10, 30), date(2026, 11, 29))


def test_should_chain_the_following_cycle() -> None:
    upcoming = following_cycle(find_cycle(date(2026, 12, 10), [date(2026, 11, 29)], 28), 28)

    assert (upcoming.start, upcoming.end, upcoming.label) == (date(2026, 12, 28), date(2027, 1, 27), "2027-01")


def test_should_compute_cash_free_from_balance_pending_items_and_card_debt() -> None:
    painel = build(date(2026, 12, 10))

    assert painel.balance == Decimal("1000.00")
    assert painel.pending_income == Decimal("550.00")
    assert painel.pending_outflows == Decimal("26.90")  # YouTube on the Inter card, not posted yet
    # Nubank card in full (166.90) + Inter bill that closes on 2026-12-24, inside this cycle (300)
    assert painel.card_debt == Decimal("466.90")
    assert painel.cash_free == Decimal("1056.20")


def test_should_charge_legacy_card_bill_in_the_cycle_it_closes_not_where_it_is_due() -> None:
    painel = build(date(2026, 12, 10))

    # next cycle: +1300 bolsa, +550 mesada, -150 gasolina, -66.90 iCloud, -26.90 YouTube, -200 reserva
    assert painel.next_cycle.label == "2027-01"
    assert painel.next_cycle.starting_free == Decimal("1056.20") + Decimal("1406.20")
    assert ("Inter Gold (fatura dez/2026)", date(2027, 1, 1)) in [(item.name, item.on) for item in painel.agenda]


def test_should_keep_an_unpaid_closed_legacy_bill_in_the_cycle_it_closed() -> None:
    unpaid = Bill(id="b1", account_id="inter-card", due_date=date(2026, 12, 1), closing_date=date(2026, 11, 23), total=Decimal("500"), paid=Decimal("0"))
    planning = parse_planning(BASE_PLANNING)

    painel = PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        [tx("bolsa-out", NUBANK, date(2026, 10, 28), "1300.00", "BOLSA ESTAGIO")],
        [unpaid],
        planning,
        Categorizer(CATEGORIES, []),
        date(2026, 11, 26),
    ).build()

    assert painel.cycle.end == date(2026, 11, 27)
    assert painel.card_debt == Decimal("500.00")


def test_should_sum_variable_spending_and_list_transactions_to_review() -> None:
    painel = build(date(2026, 12, 10))

    assert dict(painel.spending) == {"Alimentação": Decimal("100.00")}
    assert [review.description for review in painel.reviews] == ["Pix enviado"]
    assert painel.reviews[0].amount == Decimal("40.00")


def test_should_cap_what_can_be_spent_by_remaining_limits() -> None:
    painel = build(
        date(2026, 12, 10),
        {"orcamento": [{"de": "2026-12", "limites": [{"nome": "Alimentação", "valor": 120}, {"nome": "Lazer", "valor": 200}]}]},
    )

    assert [(usage.name, usage.remaining) for usage in painel.limits] == [("Alimentação", Decimal("20.00")), ("Lazer", Decimal("200.00"))]
    assert painel.limits_free == Decimal("220.00")
    assert painel.can_spend == Decimal("220.00")
    assert painel.per_day == Decimal("12.22")


def test_should_protect_a_negative_next_cycle() -> None:
    painel = build(date(2026, 12, 10), {"planejado": [{"nome": "Viagem", "valor": 3000, "data": "2027-01-05"}]})

    assert painel.next_cycle.starting_free == Decimal("2462.40") - Decimal("3000.00")
    # next_cycle.starting_free already includes today's cash, so it is the cap itself
    assert painel.can_spend == painel.next_cycle.starting_free


def test_should_mark_pattern_income_as_received_once_it_arrives() -> None:
    received = [*BASE_TRANSACTIONS, tx("mesada", NUBANK, date(2026, 12, 20), "550.00", "Transferência Recebida|JOSE SILVA COSTA")]

    painel = build(date(2026, 12, 21), transactions=received)

    assert painel.pending_income == Decimal("0.00")


def test_should_drop_pattern_items_overdue_for_more_than_the_grace_period() -> None:
    planning = {"entrada": [*BASE_PLANNING["entrada"], {"nome": "Repasse", "valor": 142, "dia": 30, "padrao": "REPASSE"}]}

    late = build(date(2026, 12, 3), planning, [tx("bolsa", NUBANK, date(2026, 11, 29), "1300.00", "BOLSA ESTAGIO")])
    forgotten = build(date(2026, 12, 12), planning, [tx("bolsa", NUBANK, date(2026, 11, 29), "1300.00", "BOLSA ESTAGIO")])

    assert "Repasse" in [item.name for item in late.agenda]
    assert "Repasse" not in [item.name for item in forgotten.agenda]


def test_should_not_take_an_incoming_pix_as_payment_of_an_outflow() -> None:
    planning = {"saida": [{"nome": "Ar", "valor": 100, "dia": 25, "padrao": "MARTA SILVA"}]}
    received = [*BASE_TRANSACTIONS, tx("mae", NUBANK, date(2026, 12, 25), "100.00", "Transferência Recebida|Marta Silva Costa")]

    painel = build(date(2026, 12, 26), planning, received)

    assert "Ar" in [item.name for item in painel.agenda]


def test_should_only_count_items_without_day_as_paid_inside_the_cycle() -> None:
    planning = {"assinatura": [{"nome": "Claro", "valor": 60, "cartao": "Nubank Gold", "padrao": "CLARO"}]}
    previous = [*BASE_TRANSACTIONS, tx("claro-nov", NUBANK_CARD, date(2026, 11, 25), "60.00", "CLARO P FATURA", bill_month="2026-11")]

    painel = build(date(2026, 12, 10), planning, previous)

    assert "Claro" in [item.name for item in painel.agenda]


def test_should_keep_next_cycle_budget_out_of_what_can_be_spent_now() -> None:
    painel = build(
        date(2026, 12, 10),
        {
            "orcamento": [{"de": "2027-01", "limites": [{"nome": "Alimentação", "valor": 1000}]}],
            "planejado": [{"nome": "Viagem", "valor": 2000, "data": "2027-01-05"}],
        },
    )

    assert painel.next_cycle.starting_free == Decimal("462.40")
    assert painel.next_cycle.budget == Decimal("1000.00")
    assert painel.can_spend == Decimal("-537.60")


def test_should_count_legacy_card_subscription_until_it_posts_on_the_card() -> None:
    pending = build(date(2026, 12, 10))
    posted = build(
        date(2026, 12, 14),
        transactions=[*BASE_TRANSACTIONS, tx("yt", INTER_CARD, date(2026, 12, 13), "26.90", "GOOGLE YOUTUBEPREMIUM", bill_month="2026-12")],
    )

    assert "YouTube" in [item.name for item in pending.agenda]
    assert "YouTube" not in [item.name for item in posted.agenda]
    assert posted.card_debt == pending.card_debt + Decimal("26.90")
