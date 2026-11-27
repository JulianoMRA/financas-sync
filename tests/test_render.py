from datetime import date, datetime

from rich.console import Console

from financas_sync.render import (
    dump_json,
    month_label,
    render_cards,
    render_cash_flow,
    render_painel,
    render_projection,
)
from tests.test_cashflow import flow
from tests.test_painel import build
from tests.test_projection import projection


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
    assert "A revisar (1)" in text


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


def test_should_render_cards_and_serialize_painel_to_json() -> None:
    painel = build(date(2026, 12, 10))

    assert "Inter Gold (legado)" in render_text(render_cards(list(painel.cards)))
    assert '"can_spend": "2206.20"' in dump_json(painel)
