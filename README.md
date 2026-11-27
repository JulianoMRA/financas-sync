# financas-sync

Puxa do Meu Pluggy (Open Finance), por banco: validade do consentimento, contas e cartões com saldos, transações e faturas, investimentos com as movimentações do período, e empréstimos. Gera um relatório em Markdown pro vault Segundo Cérebro.

## Setup
1. Conectar os bancos em https://meu.pluggy.ai.
2. Em https://dashboard.pluggy.ai: Applications > sua aplicação > Demo > Connect Account > MeuPluggy. Cada banco vira um item; copiar o id de cada um em "Connected Items".
3. `cp .env.example .env` e preencher Client ID, Client Secret e os itemIds.
4. `python -m venv .venv` e `.venv/Scripts/python.exe -m pip install -e ".[dev]"`.

## Uso
```
.venv/Scripts/python.exe -m financas_sync                         # mês atual até hoje
.venv/Scripts/python.exe -m financas_sync --de 2026-11-01 --ate 2026-11-30
```
Saída em `data/` (fora do git): `export-<de>_<ate>.json` (bruto) e `.md` (relatório).

## Testes
```
.venv/Scripts/python.exe -m pytest
```

## Notas
- Transações via `GET /v2/transactions` (cursor). O `/transactions` antigo retorna 410 pra aplicações novas.
- A autorização do Meu Pluggy vale 1 ano. O Client Secret vale 180 dias.
- O Meu Pluggy atualiza os dados a cada 24h.
