# Arquitetura

Python 3.11+, uma dependência de execução (`rich`, pra tabelas no terminal) e `pytest` pros testes. A API do Pluggy é chamada com `urllib` da biblioteca padrão.

## Camadas

```mermaid
flowchart TB
    subgraph Entrada
        PC[pluggy_client] --> SY[sync]
        CF[config] --> SY
    end
    SY --> ST[(store<br/>SQLite)]
    subgraph Plano
        PL[planning] --- VA[validation]
        CA[categorize] --- CO[confirmations]
    end
    ST --> PA[painel]
    PL --> PA
    CA --> PA
    CO --> PA
    PA --> BI[bills]
    PA --> FO[forecast]
    PA --> PR[projection]
    PA --> CS[cashflow]
    PA --> SI[simulation]
    PA --> RE[reserve]
    PA --> RD[render]
    PA --> MO[monthly]
    PL --> PM[plan_markdown]
    MO --> MK[markdown]
    PM --> MK
```

- **Entrada:** só o `sync` fala com a rede. Todo o resto lê o SQLite.
- **Plano:** os três TOMLs (plano, regras de categoria, revisões e confirmações) são lidos e validados a cada comando. Nada do plano vai pro banco local.
- **Núcleo:** o `painel` monta o retrato do mês (o que entrou, o que falta, o que casou com o plano, o que precisa de revisão). Projeção, fluxo e simulação reaproveitam essa mesma conta, pra que os números nunca discordem entre si.
- **Saída:** `render` (terminal e JSON) e `monthly`/`plan_markdown`/`markdown` (blocos nas notas do vault).

## Módulos

| Módulo | O que faz |
|---|---|
| `__main__` | CLI `financas`: parser, um `run_*` por comando, `--json` em quase todos |
| `config` | Lê o `.env` (credenciais, itemIds, pasta de configuração, validade do Client Secret) |
| `pluggy_client` | Cliente da API do Pluggy: autenticação, paginação por cursor em `/v2/transactions`, repetição em 429, 5xx e falha de rede |
| `sync` | Puxa itens, contas, transações, faturas e investimentos e grava no banco local. Primeira vez: 12 meses; depois, desde o último sync menos 35 dias |
| `store` | SQLite com versão de schema e migrações automáticas. Guarda o JSON bruto de cada transação (coluna `raw`) |
| `domain`, `models` | Tipos (`Account`, `Transaction`, `Bill`, `Investment`) e conversão do JSON do Pluggy: valor em reais de compra internacional, nome de quem paga ou recebe o Pix, datas no fuso local |
| `planning` | Lê o `planejamento.toml`: entradas, saídas, assinaturas, cartões, reserva, orçamento e gastos planejados |
| `validation` | Valida os TOMLs e junta todos os erros numa mensagem só, com arquivo e item |
| `categorize` | Categoria de cada transação: revisão manual, depois regras do `categorias.toml`, depois o mapa das categorias do Pluggy. Também grava revisões e regras novas e mostra a prévia de uma regra |
| `confirmations` | Itens do plano marcados como feitos ou cancelados num mês |
| `bills` | Faturas: fechamento, vencimento, pagamentos já feitos, parcelas e antecipações |
| `installments` | Deduz as parcelas futuras que o banco não mandou e as põe no plano como gastos no cartão, com aviso no `status` |
| `forecast` | Cada fatura separada em confirmado (já lançado) e esperado (itens do plano que ainda vão cair nela) |
| `painel` | O núcleo: ciclo do mês, casamento do plano com o extrato, agenda do que falta, limites, lista "a revisar" e "pode gastar" |
| `projection` | Mês a mês: entradas, saídas, limites, folga e acumulado |
| `cashflow` | Saldo dia a dia, com o dia mais apertado |
| `simulation` | Aplica um cenário (compra, parcelamento, assinatura, entrada) numa cópia do plano e compara a projeção antes e depois |
| `reserve` | Reserva de emergência: o que foi pedido até o mês contra o que está investido |
| `health` | Saúde das conexões, validade do consentimento e do Client Secret |
| `reconciliation` | Põe cada compra lançada na fatura do `billId` e confere a última fatura fechada de cada cartão com o total do banco (saldo corrido) |
| `monthly`, `plan_markdown`, `markdown` | Resumo do mês e do plano em Markdown, escritos só entre os marcadores `<!-- financas:inicio -->` e `<!-- financas:fim -->` |
| `render` | Tabelas do `rich` e serialização em JSON |
| `report` | Export bruto do formato antigo (Markdown e JSON) |

## Decisões

- **Mês do calendário.** "Quanto posso gastar" conta de 1 ao último dia do mês, não pelo ciclo do cartão ou do salário. A renda é uma entrada prevista como as outras.
- **Nada é pago por suposição.** Item do plano com `padrao` só conta como realizado quando a transação aparece com o valor certo. Se atrasa, vira "não identificado" em vez de sumir, inclusive na virada do mês: o painel e o fluxo do mês atual levam o que os meses anteriores deixaram pendente.
- **Uma transação paga um item só.** Evita que um Pix realize dois itens diferentes. A exceção é um Pix da mesma pessoa no mesmo dia que paga um grupo de itens (por exemplo, mesada e repasse juntos).
- **Cartão sai no vencimento.** No fluxo, a fatura sai inteira no dia em que vence, aberta em confirmado e esperado.
- **O TOML é a fonte, a nota só mostra.** As notas do vault recebem blocos gerados; contexto e decisões ficam fora dos marcadores e nunca são tocados.
- **Sem lançamento manual.** O que o banco vê vem do banco. À mão só entra o que ele não vê (dinheiro em espécie, combinado futuro), como item do plano.
