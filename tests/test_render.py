from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

from rich.console import Console

from financas_sync.categorize import Rule, RulePreview
from financas_sync.domain import BankItem, Transaction
from financas_sync.health import check_health
from financas_sync.planning import Planned
from financas_sync.render import (
    dump_json,
    month_label,
    render_bill_forecasts,
    render_cards,
    render_cash_flow,
    render_painel,
    render_projection,
    render_reserve,
    render_rule_preview,
    render_simulation,
    render_status,
    render_warnings,
)
from financas_sync.reserve import ReserveStatus
from financas_sync.simulation import Scenario, simulate
from tests.test_cashflow import flow
from tests.test_forecast import forecasts
from tests.test_painel import NUBANK, build
from tests.test_projection import projection
from tests.test_simulation import PLANNING, builder_for

HEALTHY_BANK = BankItem("i1", "MeuPluggy", "UPDATED", "SUCCESS", datetime(2026, 11, 27, 8, 0), date(2027, 11, 26))


def render_text(renderable: object) -> str:
    console = Console(width=140, record=True, color_system=None)
    console.print(renderable)
    return console.export_text()


def test_should_label_months_in_portuguese() -> None:
    assert month_label("2027-01") == "jan/2027"


def test_should_render_headline_agenda_and_reviews() -> None:
    painel = build(date(2026, 12, 10))

    text = render_text(render_painel(painel, datetime(2026, 12, 10, 8, 0), datetime(2026, 12, 10, 9, 0)))

    assert "Pode gastar até 31/12: R$ 2.206,20" in text
    assert "Mesada" in text
    assert "A revisar: gastos (1)" in text


def test_should_mark_overdue_items_as_not_identified() -> None:
    painel = build(date(2026, 12, 10), {"planejado": [{"nome": "Passagens", "valor": 360, "data": "2026-12-08"}]})

    text = render_text(render_painel(painel, datetime(2026, 12, 10, 8, 0), datetime(2026, 12, 10, 9, 0)))

    assert "Passagens (não identificado)" in text
    assert "financas confirmar" in text


def test_should_render_the_projection_and_its_lowest_month() -> None:
    result = projection(date(2026, 12, 10), 3, {"planejado": [{"nome": "Notebook", "valor": 6000, "data": "2027-02-10"}]})

    text = render_text(render_projection(result))

    assert "fev/2027" in text
    assert "-R$ 981,40" in text
    assert "Ponto mais baixo: fev/2027" in text
    assert '"slack": "-4593.80"' in dump_json(result)


def test_should_render_the_cash_flow_and_its_tightest_day() -> None:
    result = flow(date(2026, 12, 10), date(2027, 1, 31), {"planejado": [{"nome": "Viagem", "valor": 1200, "data": "2026-12-12"}]})

    text = render_text(render_cash_flow(result))

    assert "Viagem" in text
    assert "Dia mais apertado: 12/12, saldo de -R$ 200,00" in text
    assert "coberto pelos limites" in text


def test_should_open_each_bill_of_the_cash_flow_into_confirmed_and_expected() -> None:
    text = render_text(render_cash_flow(flow(date(2026, 12, 10), date(2027, 1, 31))))

    assert "Situação" in text
    assert "confirmado + esperado" in text
    assert "já lançado no cartão" in text
    assert "+ YouTube (01/12)" in text


def test_should_render_bill_forecasts_with_their_expected_items() -> None:
    text = render_text(render_bill_forecasts(forecasts(date(2026, 12, 10), date(2027, 1, 31))))

    assert "Faturas: confirmado e esperado" in text
    assert "Nubank Gold (fatura jan/2027)" in text
    assert "+ iCloud (01/01)" in text
    assert "233,80" in text
    assert '"total": "233.80"' in dump_json(forecasts(date(2026, 12, 10), date(2027, 1, 31)))


def test_should_show_in_the_painel_what_is_confirmed_and_what_is_expected() -> None:
    painel = build(date(2026, 12, 10))
    bills = forecasts(date(2026, 12, 10), date(2027, 1, 31))

    text = render_text(render_painel(painel, datetime(2026, 12, 10, 8, 0), datetime(2026, 12, 10, 9, 0), bills))

    assert "Situação" in text
    assert "esperado" in text
    assert "Faturas: confirmado e esperado" in text


def test_should_say_when_a_simulated_purchase_does_not_fit() -> None:
    result = simulate(builder_for, PLANNING, Scenario("Notebook", Decimal("6000"), on=date(2027, 2, 10)), 4)

    text = render_text(render_simulation(result))

    assert "E se: Notebook" in text
    assert "Não cabe: o acumulado fica negativo em fev/2027" in text


def test_should_say_when_a_simulated_purchase_fits() -> None:
    result = simulate(builder_for, PLANNING, Scenario("Fone", Decimal("300"), on=date(2027, 1, 5), installments=3), 4)

    assert "Cabe:" in render_text(render_simulation(result))


def test_should_not_blame_the_scenario_for_a_month_that_was_already_negative() -> None:
    planning = replace(PLANNING, planned=(Planned("Notebook", Decimal("6000"), date(2027, 2, 10)),))

    result = simulate(builder_for, planning, Scenario("Freela", Decimal("800"), on=date(2027, 3, 15), income=True), 4)
    text = render_text(render_simulation(result))

    assert "Não piora o plano" in text
    assert "já fica negativo em fev/2027" in text


def test_should_render_bank_status_and_warnings() -> None:
    now = datetime(2026, 11, 27, 12, 0)
    healthy = check_health([HEALTHY_BANK], [NUBANK], lambda account: "Nubank", now, date(2027, 5, 25))
    broken = check_health([replace(HEALTHY_BANK, status="LOGIN_ERROR")], [NUBANK], lambda account: "Nubank", now, None)

    healthy_text = render_text(render_status(healthy))
    broken_text = render_text(render_warnings(broken.warnings))

    assert "Nubank" in healthy_text and "2027-11-26" in healthy_text and "Tudo certo" in healthy_text
    assert "LOGIN_ERROR" in broken_text


def test_should_render_cards_and_serialize_painel_to_json() -> None:
    painel = build(date(2026, 12, 10))

    assert "Inter Gold (legado)" in render_text(render_cards(list(painel.cards)))
    assert '"can_spend": "2206.20"' in dump_json(painel)


def test_should_render_the_reserve_against_the_plan() -> None:
    status = ReserveStatus(Decimal("620.50"), Decimal("1000.00"), Decimal("150.00"), Decimal("400.00"))

    text = render_text(render_reserve(status))

    assert "Reserva: R$ 620,50 investidos" in text
    assert "faltam R$ 379,50" in text
    assert "este mês R$ 150,00 de R$ 400,00" in text


def test_should_render_a_rule_preview_with_shadowing_warnings() -> None:
    ana = Transaction("ana", "nu", date(2026, 11, 20), "Transferência Recebida", Decimal("35.00"), counterpart="ANA")
    preview = RulePreview((ana,), {"IFD |iFood": 2})

    text = render_text(render_rule_preview(Rule("ANA", "Namoro"), preview, lambda tx: "Nubank", saved=False))

    assert "Regra ANA -> Namoro pega 1 transação" in text
    assert "2 transações já batem na regra anterior IFD |iFood" in text
    assert "Só teste: nada foi gravado" in text
