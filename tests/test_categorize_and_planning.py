from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from financas_sync.categorize import (
    REVIEW,
    Categorizer,
    Review,
    append_review,
    load_reviews,
    parse_category_config,
)
from financas_sync.domain import Transaction
from financas_sync.planning import parse_planning

CATEGORY_DATA = {
    "variaveis": ["Alimentação", "Saúde", "Transporte"],
    "pluggy": {"Taxi and ride-hailing": "Transporte", "Same person transfer": "Ignorar"},
    "regra": [
        {"padrao": "farmacia central", "categoria": "Saúde"},
        {"padrao": "ana pereira", "categoria": REVIEW},
        {"padrao": "jose silva costa", "categoria": "Renda", "valor": 550, "tipo": "entrada"},
    ],
}


def make_transaction(description: str, amount: str, counterpart: str | None = None, category: str | None = None) -> Transaction:
    return Transaction(
        id="tx",
        account_id="acc",
        date=date(2026, 11, 20),
        description=description,
        amount=Decimal(amount),
        pluggy_category=category,
        counterpart=counterpart,
    )


def make_categorizer(reviews: list[Review] | None = None) -> Categorizer:
    return Categorizer(parse_category_config(CATEGORY_DATA), reviews or [])


def test_should_categorize_by_rule_on_description_ignoring_case() -> None:
    result = make_categorizer().categorize(
        make_transaction('Parcelamento de Compra "Farmacia Central"', "100.53"), "Nubank Gold", is_card=True
    )

    assert (result.category, result.source) == ("Saúde", "regra")


def test_should_match_rule_on_counterpart_name_and_flag_for_review() -> None:
    result = make_categorizer().categorize(
        make_transaction("Transferência enviada pelo Pix", "-170.23", counterpart="ANA PEREIRA SOUZA"), "Nubank", is_card=False
    )

    assert result.needs_review


def test_should_respect_rule_amount_and_direction() -> None:
    categorizer = make_categorizer()

    mesada = categorizer.categorize(make_transaction("Transferência Recebida|JOSE SILVA COSTA", "550.00"), "Nubank", is_card=False)
    repasse = categorizer.categorize(make_transaction("Transferência Recebida|JOSE SILVA COSTA", "120.00"), "Nubank", is_card=False)

    assert mesada.category == "Renda"
    assert repasse.category is None


def test_should_fall_back_to_pluggy_category_map() -> None:
    result = make_categorizer().categorize(make_transaction("99 SAO PAULO", "15.40", category="Taxi and ride-hailing"), "Nubank Gold", is_card=True)

    assert (result.category, result.source) == ("Transporte", "pluggy")


def test_should_prefer_manual_review_over_rules() -> None:
    transaction = make_transaction("Pix", "-170.23", counterpart="ANA PEREIRA SOUZA")
    review = Review(transaction.key, "Lazer", "Ingresso do Bloquinho")

    result = make_categorizer([review]).categorize(transaction, "Nubank", is_card=False)

    assert (result.category, result.note, result.needs_review) == ("Lazer", "Ingresso do Bloquinho", False)


def test_should_append_review_and_load_it_back(tmp_path: Path) -> None:
    path = tmp_path / "revisoes.toml"

    append_review(path, Review("abc12345", "Lazer", 'Ingresso "Bloquinho"'))
    append_review(path, Review("def67890", "Namoro"))

    assert load_reviews(path) == [Review("abc12345", "Lazer", 'Ingresso "Bloquinho"'), Review("def67890", "Namoro")]


def test_should_parse_planning_and_pick_reserve_and_budget_by_month() -> None:
    planning = parse_planning(
        {
            "entrada": [{"nome": "Bolsa", "valor": 1300, "dia": 28, "padrao": "ESTAGIO"}],
            "planejado": [{"nome": "Roupa", "valor": 300, "data": "2026-12-16", "padrao": "INDITEX"}],
            "saida": [{"nome": "Ar", "valor": 100, "dia": 25, "ate": "2027-02"}],
            "reserva": [{"de": "2027-01", "valor": 200}, {"de": "2027-02", "valor": 400}],
            "orcamento": [
                {"de": "2027-01", "limites": [{"nome": "Namoro", "valor": 250}]},
                {"de": "2027-04", "limites": [{"nome": "Outros + Saúde", "valor": 100, "categorias": ["Outros", "Saúde"]}]},
            ],
            "cartao": [{"numero": "2222", "apelido": "Inter Gold", "vencimento": 1, "fechamento": 24, "legado": True}],
            "apelidos": {"Nu Pagamentos": "Nubank"},
        }
    )

    assert planning.reserve_for("2026-12") == Decimal("0.00")
    assert planning.reserve_for("2027-01") == Decimal("200.00")
    assert planning.reserve_for("2027-06") == Decimal("400.00")
    assert planning.budget_for("2027-03").limits[0].name == "Namoro"
    assert planning.budget_for("2027-05").limits[0].categories == ("Outros", "Saúde")
    assert planning.outflows[0].active_in("2027-02") and not planning.outflows[0].active_in("2027-03")
    assert planning.nickname("GOLD", "2222") == "Inter Gold"
    assert planning.nickname("Nu Pagamentos S.A.", "123") == "Nubank"
    assert planning.planned[0].pattern == "INDITEX"


def test_should_keep_a_review_when_the_pending_transaction_posts_on_another_day() -> None:
    pending = make_transaction("UBER *TRIP", "-23.50")
    review = review_of(pending, "Namoro", "Volta da casa da Ana")
    posted = replace(pending, id="tx-posted", date=date(2026, 11, 22))

    result = make_categorizer([review]).categorize(posted, "Nubank", is_card=False)

    assert (result.category, result.note) == ("Namoro", "Volta da casa da Ana")


def test_should_not_carry_a_review_to_a_similar_transaction_far_away() -> None:
    pending = make_transaction("UBER *TRIP", "-23.50", category="Taxi and ride-hailing")
    review = review_of(pending, "Namoro")
    next_month = replace(pending, id="tx-later", date=date(2026, 12, 20))

    assert make_categorizer([review]).categorize(next_month, "Nubank", is_card=False).category == "Transporte"


def test_should_report_reviews_that_no_longer_match_any_transaction() -> None:
    kept = make_transaction("iFood", "-30.00")
    gone = replace(make_transaction("Loja X", "-80.00"), date=date(2026, 11, 21))
    categorizer = make_categorizer([review_of(kept, "Namoro"), review_of(gone, "Compras")])

    assert [review.description for review in categorizer.orphan_reviews([kept])] == ["Loja X"]


def test_should_ignore_old_reviews_outside_the_stored_history() -> None:
    old = replace(make_transaction("Loja antiga", "-80.00"), date=date(2025, 1, 10))
    current = make_transaction("iFood", "-30.00")

    assert make_categorizer([review_of(old, "Compras")]).orphan_reviews([current]) == []


def test_should_save_review_context_and_load_it_back(tmp_path: Path) -> None:
    path = tmp_path / "revisoes.toml"
    review = review_of(make_transaction("UBER *TRIP", "-23.50"), "Namoro", "nota")

    append_review(path, review)

    assert load_reviews(path) == [review]


def review_of(transaction: Transaction, category: str, note: str | None = None) -> Review:
    return Review(
        transaction.key,
        category,
        note,
        account_id=transaction.account_id,
        on=transaction.date,
        amount=transaction.amount,
        description=transaction.description,
    )


def test_should_find_a_planned_item_by_name_ignoring_case() -> None:
    planning = parse_planning(
        {
            "entrada": [{"nome": "Mesada da Vó Zélia", "valor": 550}],
            "planejado": [{"nome": "Passagens", "valor": 360, "data": "2026-12-08"}],
        }
    )

    assert planning.item_name("mesada da vó zélia") == "Mesada da Vó Zélia"
    assert planning.item_name("Passagens") == "Passagens"
    assert planning.item_name("Viagem") is None
