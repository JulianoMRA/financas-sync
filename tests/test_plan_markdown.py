from datetime import date

from financas_sync.plan_markdown import plan_markdown
from financas_sync.planning import parse_planning

PLANNING = parse_planning(
    {
        "cartao": [{"numero": "1111", "apelido": "Nubank Gold", "vencimento": 22, "fechamento": 15}],
        "entrada": [
            {"nome": "Bolsa do ESTAGIO", "valor": 1300, "dia": 28, "padrao": "FUNDACAO"},
            {"nome": "Repasse (CURSO)", "valor": 142, "dia": 30, "ate": "2027-04"},
            {"nome": "svg-sys", "valor": 200, "dia": 10, "de": "2027-01", "ate": "2028-12"},
        ],
        "saida": [{"nome": "Gasolina", "valor": 150, "dia": 28}],
        "assinatura": [{"nome": "Claude Pro", "valor": 110, "cartao": "Nubank Gold", "dia": 27, "de": "2026-12"}],
        "reserva": [{"de": "2027-01", "valor": 200}, {"de": "2027-02", "valor": 400}],
        "orcamento": [{"de": "2027-01", "limites": [{"nome": "Namoro", "valor": 250}]}],
        "planejado": [
            {"nome": "Passagens", "valor": 360, "data": "2026-12-08", "cartao": "Nubank Gold"},
            {"nome": "Antigo", "valor": 50, "data": "2026-10-01"},
        ],
    }
)


def test_should_render_every_part_of_the_plan() -> None:
    text = plan_markdown(PLANNING, date(2026, 12, 10))

    assert "## Plano (gerado do planejamento.toml)" in text
    assert "| Bolsa do ESTAGIO | R$ 1.300,00 | 28 | sempre |" in text
    assert "| Repasse (CURSO) | R$ 142,00 | 30 | até abr/2027 |" in text
    assert "| svg-sys | R$ 200,00 | 10 | de jan/2027 a dez/2028 |" in text
    assert "| Claude Pro | R$ 110,00 | Nubank Gold | 27 | de dez/2026 |" in text
    assert "| Nubank Gold | 15 | 22 | em uso |" in text
    assert "| jan/2027 | R$ 200,00 |" in text
    assert "| Namoro | R$ 250,00 |" in text
    assert "| 08/12/2026 | Passagens | R$ 360,00 | Nubank Gold |" in text


def test_should_sum_what_is_active_in_the_current_month() -> None:
    text = plan_markdown(PLANNING, date(2026, 12, 10))

    assert "Entradas fixas em dez/2026: R$ 1.442,00" in text  # bolsa + repasse; svg-sys só a partir de jan
    assert "Saídas fixas + assinaturas em dez/2026: R$ 260,00" in text


def test_should_leave_past_planned_purchases_out() -> None:
    assert "Antigo" not in plan_markdown(PLANNING, date(2026, 12, 10))
