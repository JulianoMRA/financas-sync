from datetime import date
from decimal import Decimal
from typing import Any

from financas_sync.categorize import Categorizer, Review, parse_category_config
from financas_sync.confirmations import CANCELLED, DONE, Confirmation
from financas_sync.domain import Account, Bill, Transaction
from financas_sync.painel import Painel, PainelBuilder, month_cycle, next_month_cycle
from financas_sync.planning import parse_planning

NUBANK = Account(id="nu", item_id="i1", kind="BANK", name="Nu Pagamentos S.A.", number="1", balance=Decimal("1000.00"))
NUBANK_CARD = Account(id="nu-card", item_id="i1", kind="CREDIT", name="gold", number="1111", balance=Decimal("100.00"))
INTER_CARD = Account(id="inter-card", item_id="i2", kind="CREDIT", name="GOLD", number="2222", balance=Decimal("300.00"))

BASE_PLANNING: dict[str, Any] = {
    "entrada": [
        {"nome": "Bolsa", "valor": 1300, "dia": 28, "padrao": "BOLSA ESTAGIO"},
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
    tx("mesada-nov", NUBANK, date(2026, 11, 20), "550.00", "Transferência Recebida|JOSE SILVA COSTA"),
    tx("bolsa", NUBANK, date(2026, 11, 29), "1300.00", "Pix recebido BOLSA ESTAGIO"),
    tx("ifood", NUBANK_CARD, date(2026, 12, 5), "100.00", "iFood", pluggy_category="Food delivery", bill_month="2027-01"),
    tx("icloud", NUBANK_CARD, date(2026, 12, 1), "66.90", "APPLE.COM/BILL", pluggy_category="Digital services", bill_month="2027-01"),
    tx("ana", NUBANK, date(2026, 12, 6), "-40.00", "Pix enviado", counterpart="ANA PEREIRA SOUZA"),
    tx("inter-parcela", INTER_CARD, date(2026, 8, 1), "300.00", "GPU 6/10", bill_month="2026-12"),
]

INTER_CLOSED = Bill(id="b1", account_id="inter-card", due_date=date(2026, 12, 1), closing_date=date(2026, 11, 23), total=Decimal("500"), paid=Decimal("500"))


def build(
    today: date,
    planning_overrides: dict[str, Any] | None = None,
    transactions: list[Transaction] | None = None,
    confirmations: list[Confirmation] | None = None,
) -> Painel:
    planning = parse_planning({**BASE_PLANNING, **(planning_overrides or {})})
    return PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        transactions if transactions is not None else BASE_TRANSACTIONS,
        [INTER_CLOSED],
        planning,
        Categorizer(CATEGORIES, []),
        today,
        confirmations or [],
    ).build()


def test_should_use_the_calendar_month_as_cycle() -> None:
    cycle = month_cycle(date(2026, 12, 10))

    assert (cycle.start, cycle.end, cycle.label) == (date(2026, 12, 1), date(2026, 12, 31), "2026-12")
    assert cycle.days_left(date(2026, 12, 10)) == 22


def test_should_chain_the_following_month() -> None:
    upcoming = next_month_cycle(month_cycle(date(2026, 12, 10)))

    assert (upcoming.start, upcoming.end, upcoming.label) == (date(2027, 1, 1), date(2027, 1, 31), "2027-01")


def test_should_compute_cash_free_from_balance_pending_items_and_card_debt() -> None:
    painel = build(date(2026, 12, 10))

    assert painel.balance == Decimal("1000.00")
    # bolsa on the 28th (the November one does not count for December) + mesada
    assert painel.pending_income == Decimal("1850.00")
    # gasolina + YouTube on the Inter card, not posted yet
    assert painel.pending_outflows == Decimal("176.90")
    # Nubank card in full (166.90) + Inter bill that closes on 2026-12-24 (300)
    assert painel.card_debt == Decimal("466.90")
    assert painel.cash_free == Decimal("2206.20")


def test_should_charge_legacy_card_bill_in_the_month_it_closes_not_where_it_is_due() -> None:
    painel = build(date(2026, 12, 10))

    # January: +1300 bolsa, +550 mesada, -150 gasolina, -66.90 iCloud, -26.90 YouTube, -200 reserva
    assert painel.next_cycle.label == "2027-01"
    assert painel.next_cycle.starting_free == Decimal("2206.20") + Decimal("1406.20")
    assert ("Inter Gold (fatura dez/2026)", date(2027, 1, 1)) in [(item.name, item.on) for item in painel.agenda]


def test_should_keep_an_unpaid_closed_legacy_bill_in_the_month_it_closed() -> None:
    unpaid = Bill(id="b1", account_id="inter-card", due_date=date(2026, 12, 1), closing_date=date(2026, 11, 23), total=Decimal("500"), paid=Decimal("0"))

    painel = PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        [],
        [unpaid],
        parse_planning(BASE_PLANNING),
        Categorizer(CATEGORIES, []),
        date(2026, 11, 26),
    ).build()

    assert painel.cycle.end == date(2026, 11, 30)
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
    assert painel.per_day == Decimal("10.00")


def test_should_cap_by_what_is_left_at_the_end_of_next_month() -> None:
    painel = build(date(2026, 12, 10), {"planejado": [{"nome": "Viagem", "valor": 4000, "data": "2027-01-05"}]})

    assert painel.next_cycle.starting_free == Decimal("3612.40") - Decimal("4000.00")
    # next_cycle.starting_free already includes today's cash, so it is the cap itself
    assert painel.can_spend == painel.next_cycle.starting_free


def test_should_mark_pattern_income_as_received_once_it_arrives() -> None:
    received = [*BASE_TRANSACTIONS, tx("mesada", NUBANK, date(2026, 12, 20), "550.00", "Transferência Recebida|JOSE SILVA COSTA")]

    painel = build(date(2026, 12, 21), transactions=received)

    assert painel.pending_income == Decimal("1300.00")  # only the bolsa of the 28th is still to come


def test_should_flag_overdue_income_instead_of_assuming_it_arrived() -> None:
    planning = {"entrada": [*BASE_PLANNING["entrada"], {"nome": "Repasse", "valor": 142, "dia": 1, "padrao": "REPASSE", "de": "2026-12"}]}

    waiting = build(date(2026, 12, 5), planning, [])
    overdue = build(date(2026, 12, 12), planning, [])

    assert [(item.name, item.late) for item in waiting.agenda if item.name == "Repasse"] == [("Repasse", False)]
    assert [(item.name, item.late) for item in overdue.agenda if item.name == "Repasse"] == [("Repasse", True)]
    # Overdue income is shown but no longer counted as money coming in.
    assert overdue.pending_income == Decimal("1850.00")


def test_should_keep_counting_an_overdue_outflow() -> None:
    planning = {"saida": [{"nome": "Academia", "valor": 54, "dia": 1, "padrao": "PAULO", "de": "2026-12"}]}

    painel = build(date(2026, 12, 12), planning, [])

    assert [(item.name, item.late) for item in painel.agenda if item.name == "Academia"] == [("Academia", True)]
    assert painel.pending_outflows == Decimal("147.80")  # Academia + YouTube + iCloud


def test_should_flag_a_planned_purchase_without_pattern_once_its_date_passes() -> None:
    planning = {"planejado": [{"nome": "Passagens", "valor": 360, "data": "2026-12-08"}]}

    painel = build(date(2026, 12, 10), planning)

    assert [(item.name, item.late) for item in painel.agenda if item.name == "Passagens"] == [("Passagens", True)]


def test_should_keep_a_planned_item_of_an_earlier_month_until_it_is_confirmed() -> None:
    planning = {
        "planejado": [
            {"nome": "Resto da gasolina", "valor": 50, "data": "2026-11-30"},
            {"nome": "Conserto", "valor": 80, "data": "2026-10-15"},
        ]
    }

    painel = build(date(2026, 12, 1), planning)
    without = build(date(2026, 12, 1))
    confirmed = build(date(2026, 12, 1), planning, confirmations=[Confirmation("Resto da gasolina", "2026-11", DONE)])

    assert [(item.on, item.name, item.late) for item in painel.agenda if item.kind == "planejado"] == [
        (date(2026, 10, 15), "Conserto", True),
        (date(2026, 11, 30), "Resto da gasolina", True),
    ]
    assert without.cash_free - painel.cash_free == Decimal("130.00")
    assert [item.name for item in confirmed.agenda if item.kind == "planejado"] == ["Conserto"]


def test_should_carry_a_recurring_item_the_bank_did_not_show_last_month() -> None:
    planning = {"saida": [{"nome": "Academia", "valor": 54, "dia": 25, "padrao": "PAULO"}]}

    early = build(date(2026, 12, 3), planning)
    later = build(date(2026, 12, 10), planning)

    assert [(item.on, item.late) for item in early.agenda if item.name == "Academia"] == [
        (date(2026, 11, 25), False),
        (date(2026, 12, 25), False),
    ]
    assert [(item.on, item.late) for item in later.agenda if item.name == "Academia"] == [
        (date(2026, 11, 25), True),
        (date(2026, 12, 25), False),
    ]
    assert later.pending_outflows == Decimal("134.90")  # both Academia + YouTube (the iCloud already posted)


def test_should_carry_last_month_income_but_stop_counting_it_once_overdue() -> None:
    planning = {"entrada": [*BASE_PLANNING["entrada"], {"nome": "Repasse", "valor": 142, "dia": 30, "padrao": "REPASSE", "de": "2026-11", "ate": "2026-11"}]}

    waiting = build(date(2026, 12, 1), planning)
    overdue = build(date(2026, 12, 12), planning)

    assert [(item.name, item.late) for item in waiting.agenda if item.name == "Repasse"] == [("Repasse", False)]
    assert waiting.pending_income == Decimal("1992.00")
    assert [(item.name, item.late) for item in overdue.agenda if item.name == "Repasse"] == [("Repasse", True)]
    assert overdue.pending_income == Decimal("1850.00")


def test_should_settle_an_item_of_last_month_with_a_charge_that_posts_late() -> None:
    planning = {"assinatura": [{"nome": "Claro", "valor": 64.90, "dia": 28, "cartao": "Nubank Gold", "padrao": "CLARO", "ate": "2026-11"}]}
    late = [*BASE_TRANSACTIONS, tx("claro", NUBANK_CARD, date(2026, 12, 3), "64.90", "CLARO P FATURA", bill_month="2026-12")]

    painel = build(date(2026, 12, 5), planning, late)

    assert "Claro" not in [item.name for item in painel.agenda]


def test_should_keep_a_late_planned_purchase_out_of_this_month_limits() -> None:
    planning = {"planejado": [{"nome": "Roupa", "valor": 300, "data": "2026-11-28", "padrao": "INDITEX"}]}
    bought = [
        *BASE_TRANSACTIONS,
        tx("roupa", NUBANK_CARD, date(2026, 12, 2), "289.00", "INDITEX BRASIL", pluggy_category="Food delivery", bill_month="2026-12"),
    ]

    painel = build(date(2026, 12, 5), planning, bought)

    assert "Roupa" not in [item.name for item in painel.agenda]
    assert dict(painel.spending) == {"Alimentação": Decimal("100.00")}


def test_should_not_take_this_month_payment_as_the_late_one_of_last_month() -> None:
    without_november = [transaction for transaction in BASE_TRANSACTIONS if transaction.id != "mesada-nov"]
    received = [*without_november, tx("mesada", NUBANK, date(2026, 12, 20), "550.00", "Transferência Recebida|JOSE SILVA COSTA")]

    painel = build(date(2026, 12, 21), transactions=received)

    assert [(item.on, item.late) for item in painel.agenda if item.name == "Mesada"] == [(date(2026, 11, 20), True)]


def test_should_not_carry_recurring_items_from_before_last_month() -> None:
    planning = {"saida": [{"nome": "Academia", "valor": 54, "dia": 25, "padrao": "PAULO", "ate": "2026-11"}]}

    painel = build(date(2027, 1, 5), planning)

    assert "Academia" not in [item.name for item in painel.agenda]


def test_should_not_carry_recurring_items_without_a_day() -> None:
    planning = {"assinatura": [{"nome": "Claro", "valor": 60, "cartao": "Nubank Gold", "padrao": "CLARO", "ate": "2026-11"}]}

    painel = build(date(2026, 12, 10), planning)

    assert "Claro" not in [item.name for item in painel.agenda]


def test_should_drop_items_confirmed_as_done_or_cancelled() -> None:
    planning = {
        "entrada": [*BASE_PLANNING["entrada"], {"nome": "Repasse", "valor": 142, "dia": 1, "padrao": "REPASSE", "de": "2026-12"}],
        "planejado": [
            {"nome": "Passagens", "valor": 360, "data": "2026-12-08"},
            {"nome": "Viagem", "valor": 2000, "data": "2027-01-05"},
        ],
    }
    confirmations = [
        Confirmation("Repasse", "2026-12", DONE),
        Confirmation("Passagens", "2026-12", DONE),
        Confirmation("Viagem", "2027-01", CANCELLED),
    ]

    painel = build(date(2026, 12, 12), planning, [], confirmations)
    unconfirmed = build(date(2026, 12, 12), planning, [])

    assert not {"Repasse", "Passagens"} & {item.name for item in painel.agenda}
    assert painel.next_cycle.starting_free - unconfirmed.next_cycle.starting_free == Decimal("2360.00")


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

    assert painel.next_cycle.starting_free == Decimal("1612.40")
    assert painel.next_cycle.budget == Decimal("1000.00")
    assert painel.can_spend == Decimal("612.40")


def test_should_count_legacy_card_subscription_until_it_posts_on_the_card() -> None:
    pending = build(date(2026, 12, 10))
    posted = build(
        date(2026, 12, 14),
        transactions=[*BASE_TRANSACTIONS, tx("yt", INTER_CARD, date(2026, 12, 13), "26.90", "GOOGLE YOUTUBEPREMIUM", bill_month="2026-12")],
    )

    assert "YouTube" in [item.name for item in pending.agenda]
    assert "YouTube" not in [item.name for item in posted.agenda]
    assert posted.card_debt == pending.card_debt + Decimal("26.90")


def test_should_recognize_one_pix_that_pays_several_items_from_the_same_person() -> None:
    planning = {"entrada": [*BASE_PLANNING["entrada"], {"nome": "Repasse", "valor": 120, "dia": 20, "padrao": "JOSE SILVA", "de": "2026-12"}]}
    lumped = [*BASE_TRANSACTIONS, tx("junto", NUBANK, date(2026, 12, 20), "670.00", "Transferência Recebida|JOSE SILVA COSTA")]

    painel = build(date(2026, 12, 21), planning, lumped)

    assert [item.name for item in painel.agenda if item.kind == "entrada"] == ["Bolsa"]


def test_should_drop_a_planned_purchase_once_it_shows_up() -> None:
    planning = {"planejado": [{"nome": "Roupa", "valor": 300, "data": "2026-12-16", "padrao": "INDITEX"}]}
    bought = [*BASE_TRANSACTIONS, tx("roupa", NUBANK_CARD, date(2026, 12, 12), "289.00", "INDITEX BRASIL", bill_month="2027-01")]

    waiting = build(date(2026, 12, 10), planning)
    done = build(date(2026, 12, 13), planning, bought)

    assert "Roupa" in [item.name for item in waiting.agenda]
    assert "Roupa" not in [item.name for item in done.agenda]


def installment(tx_id: str, day: date, number: int, total: int, bill_month: str, amount: str = "50.00") -> Transaction:
    return tx(
        tx_id,
        NUBANK_CARD,
        day,
        amount,
        f"Mercado*Mercadolivre {number}/{total}",
        pluggy_category="Food delivery",
        bill_month=bill_month,
        installment_number=number,
        total_installments=total,
    )


def test_should_count_each_installment_in_the_month_its_bill_is_due() -> None:
    transactions = [
        installment("p2", date(2026, 10, 20), 2, 3, "2026-12"),
        installment("p3", date(2026, 10, 20), 3, 3, "2027-01"),
    ]

    december = build(date(2026, 12, 10), transactions=transactions)
    january = build(date(2027, 1, 10), transactions=transactions)

    assert dict(december.spending) == {"Alimentação": Decimal("50.00")}
    assert dict(january.spending) == {"Alimentação": Decimal("50.00")}


def test_should_keep_anticipated_installments_out_of_spending_and_reviews() -> None:
    transactions = [
        installment("p4", date(2026, 11, 15), 4, 6, "2026-12"),
        installment("p5", date(2026, 11, 25), 5, 6, "2026-12"),
        installment("p6", date(2026, 11, 25), 6, 6, "2026-12"),
    ]

    painel = build(date(2026, 12, 10), transactions=transactions)

    assert dict(painel.spending) == {"Alimentação": Decimal("50.00")}
    assert painel.reviews == ()


def test_should_keep_two_identical_purchases_as_regular_installments() -> None:
    transactions = [
        installment("a1", date(2026, 12, 2), 1, 2, "2026-12"),
        installment("b1", date(2026, 12, 3), 1, 2, "2026-12"),
    ]

    painel = build(date(2026, 12, 10), transactions=transactions)

    assert dict(painel.spending) == {"Alimentação": Decimal("100.00")}


def test_should_warn_about_reviews_that_lost_their_transaction() -> None:
    lost = Review("deadbeef", "Lazer", account_id="nu", on=date(2026, 12, 2), amount=Decimal("-55.00"), description="Show")
    painel = PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        BASE_TRANSACTIONS,
        [INTER_CLOSED],
        parse_planning(BASE_PLANNING),
        Categorizer(CATEGORIES, [lost], BASE_TRANSACTIONS),
        date(2026, 12, 10),
    ).build()

    assert [review.description for review in painel.orphan_reviews] == ["Show"]


def test_should_net_a_reviewed_reimbursement_against_its_category() -> None:
    show = tx("show", NUBANK_CARD, date(2026, 12, 3), "100.00", "Ingresso", pluggy_category="Food delivery", bill_month="2027-01")
    refund = tx("refund", NUBANK, date(2026, 12, 4), "35.00", "Transferência Recebida", counterpart="ANA PEREIRA SOUZA")
    review = Review(refund.key, "Alimentação", "Ana pagou a parte dela")
    painel = PainelBuilder(
        [NUBANK, NUBANK_CARD, INTER_CARD],
        [show, refund],
        [INTER_CLOSED],
        parse_planning(BASE_PLANNING),
        Categorizer(CATEGORIES, [review], [show, refund]),
        date(2026, 12, 10),
    ).build()

    assert dict(painel.spending) == {"Alimentação": Decimal("65.00")}


def test_should_list_unplanned_income_apart_from_spending_to_review() -> None:
    refund = tx("refund", NUBANK, date(2026, 12, 4), "35.00", "Transferência Recebida", counterpart="ANA PEREIRA SOUZA")

    painel = build(date(2026, 12, 10), transactions=[*BASE_TRANSACTIONS, refund])

    assert [(item.description, item.direction) for item in painel.reviews] == [
        ("Transferência Recebida", "entrada"),
        ("Pix enviado", "saida"),
    ]


def test_should_not_take_a_pix_with_another_amount_as_the_planned_one() -> None:
    planning = {"entrada": [*BASE_PLANNING["entrada"], {"nome": "Repasse", "valor": 142, "dia": 30, "padrao": "JOSE SILVA"}]}
    gift = [*BASE_TRANSACTIONS, tx("presente", NUBANK, date(2026, 12, 28), "130.00", "Transferência Recebida|JOSE SILVA COSTA")]

    painel = build(date(2026, 12, 29), planning, gift)

    assert "Repasse" in [item.name for item in painel.agenda]


def test_should_accept_another_amount_within_the_item_tolerance() -> None:
    planning = {"assinatura": [{"nome": "Claro", "valor": 60, "cartao": "Nubank Gold", "padrao": "CLARO", "tolerancia": 0.1}]}
    posted = [*BASE_TRANSACTIONS, tx("claro", NUBANK_CARD, date(2026, 12, 3), "64.00", "CLARO P FATURA", bill_month="2027-01")]

    painel = build(date(2026, 12, 10), planning, posted)

    assert "Claro" not in [item.name for item in painel.agenda]


def test_should_use_each_transaction_for_one_item_only() -> None:
    planning = {
        "entrada": [
            *BASE_PLANNING["entrada"],
            {"nome": "Repasse A", "valor": 120, "dia": 20, "padrao": "JOSE SILVA", "de": "2026-12"},
            {"nome": "Repasse B", "valor": 120, "dia": 22, "padrao": "JOSE SILVA", "de": "2026-12"},
        ]
    }
    one = [*BASE_TRANSACTIONS, tx("repasse", NUBANK, date(2026, 12, 21), "120.00", "Transferência Recebida|JOSE SILVA COSTA")]

    painel = build(date(2026, 12, 23), planning, one)

    assert len([item for item in painel.agenda if item.name.startswith("Repasse")]) == 1


def test_should_list_a_pix_from_a_planned_person_outside_the_item_window_as_unplanned_income() -> None:
    early = [*BASE_TRANSACTIONS, tx("presente", NUBANK, date(2026, 12, 5), "550.00", "Transferência Recebida|JOSE SILVA COSTA")]

    painel = build(date(2026, 12, 6), transactions=early)

    assert ("Transferência Recebida|JOSE SILVA COSTA", "entrada") in [(item.description, item.direction) for item in painel.reviews]
    assert "Mesada" in [item.name for item in painel.agenda]


def test_should_keep_a_planned_purchase_out_of_the_limits_once_it_shows_up() -> None:
    planning = {"planejado": [{"nome": "Roupa", "valor": 300, "data": "2026-12-16", "padrao": "INDITEX"}]}
    bought = [
        *BASE_TRANSACTIONS,
        tx("roupa", NUBANK_CARD, date(2026, 12, 12), "289.00", "INDITEX BRASIL", pluggy_category="Food delivery", bill_month="2027-01"),
    ]

    painel = build(date(2026, 12, 13), planning, bought)

    assert dict(painel.spending) == {"Alimentação": Decimal("100.00")}


def test_should_count_a_purchase_paid_at_once_on_a_legacy_card() -> None:
    bought = [*BASE_TRANSACTIONS, tx("lanche", INTER_CARD, date(2026, 12, 5), "50.00", "iFood", pluggy_category="Food delivery", bill_month="2026-12")]

    painel = build(date(2026, 12, 10), transactions=bought)

    assert dict(painel.spending) == {"Alimentação": Decimal("150.00")}


def test_should_list_a_legacy_card_purchase_without_category_to_review() -> None:
    bought = [*BASE_TRANSACTIONS, tx("loja", INTER_CARD, date(2026, 12, 6), "80.00", "LOJA DO BAIRRO", bill_month="2026-12")]

    painel = build(date(2026, 12, 10), transactions=bought)

    assert [(review.account, review.description, review.amount) for review in painel.reviews if review.account == "Inter Gold"] == [
        ("Inter Gold", "LOJA DO BAIRRO", Decimal("80.00"))
    ]


def test_should_keep_legacy_card_installments_out_of_limits_and_reviews() -> None:
    # The projection already counts a legacy card's installments in its bills, on top of the limits.
    installment = tx(
        "parcela", INTER_CARD, date(2026, 11, 10), "122.49", "LOJA ONLINE 7/12",
        pluggy_category="Food delivery", bill_month="2026-11", installment_number=7, total_installments=12,
    )
    no_category = tx(
        "parcela-2", INTER_CARD, date(2026, 11, 10), "73.00", "LOJA DE ROUPA 7/10",
        bill_month="2026-11", installment_number=7, total_installments=10,
    )

    painel = build(date(2026, 12, 10), transactions=[*BASE_TRANSACTIONS, installment, no_category])

    assert dict(painel.spending) == {"Alimentação": Decimal("100.00")}
    assert "Inter Gold" not in [review.account for review in painel.reviews]
