# financas-sync

Finanças pessoais a partir do Open Finance (Meu Pluggy). Puxa contas, cartões, transações, faturas, investimentos e empréstimos dos bancos conectados, guarda num SQLite local e responde no terminal: quanto ainda dá pra gastar no mês, o que falta acontecer, gasto por categoria contra o limite e como estão as faturas.

## Por que existe
A ferramenta nasceu dentro de um "Segundo Cérebro": um vault de notas em Markdown (aberto no Obsidian) operado com o Claude Code, onde ficam tarefas, faculdade, trabalho e finanças. No financeiro, o problema era sempre o mesmo: planilha e conta à mão erram, e o banco já sabe quase tudo. Então a divisão ficou assim:

- **O banco diz o que aconteceu.** Saldos, compras, parcelas e faturas vêm do Open Finance, pelo Meu Pluggy (gratuito pra uso pessoal). Ninguém lança gasto à mão.
- **O plano diz o que vai acontecer.** Renda, contas fixas, assinaturas, gastos planejados, reserva e limites por categoria ficam num `planejamento.toml`, dentro do vault.
- **A ferramenta cruza os dois.** Casa cada item do plano com a transação real que o pagou, mostra o que falta acontecer e responde "quanto posso gastar?", "vou ficar no vermelho em algum dia?" e "dá pra parcelar isso?".
- **O Claude conversa por cima.** Todo comando tem `--json`; uma skill do Claude Code ensina a responder perguntas de dinheiro só com os números dos comandos, nunca com conta de cabeça. Os resumos do mês e do plano são escritos direto nas notas do vault.

## Como funciona
```mermaid
flowchart LR
    B[Bancos] -->|Open Finance| MP[Meu Pluggy]
    MP -->|API Pluggy| S[financas sync]
    S --> DB[(data/financas.db<br/>SQLite)]
    P[planejamento.toml<br/>categorias.toml<br/>revisoes.toml] --> C
    DB --> C[painel · faturas · fluxo<br/>projecao · simular]
    C --> T[terminal]
    C --> J[--json pro Claude]
    C --> N[notas do vault<br/>entre marcadores]
```

- O `sync` roda sozinho a cada 6 horas (no Windows, uma tarefa do Agendador chamando `pythonw -m financas_sync sync`; no Linux ou macOS, um cron faz o mesmo). Os comandos de leitura usam só o banco local, então respondem na hora e sem rede.
- O mapa dos módulos está em [docs/arquitetura.md](docs/arquitetura.md). O que aprendemos sobre os dados que o Pluggy devolve (sinais, faturas, parcelas, pegadinhas) está em [docs/dados-do-pluggy.md](docs/dados-do-pluggy.md). Um exemplo de skill do Claude Code que usa a ferramenta está em [docs/skill-financas.md](docs/skill-financas.md).

## Setup
1. Conectar os bancos em https://meu.pluggy.ai.
2. Em https://dashboard.pluggy.ai: Applications > sua aplicação > Demo > Connect Account > MeuPluggy. Cada banco vira um item; copiar o id de cada um em "Connected Items".
3. `cp .env.example .env` e preencher Client ID, Client Secret e os itemIds.
4. Copiar `planejamento.toml.example` e `categorias.toml.example` (sem o `.example`) pra pasta de configuração e preencher. A pasta é a do `FINANCAS_CONFIG_DIR` no `.env` (padrão: a raiz do projeto). Os TOMLs ficam fora do git.
5. `python -m venv .venv` e `.venv/Scripts/python.exe -m pip install -e ".[dev]"`.
6. Rodar `financas sync` uma vez à mão (puxa 12 meses) e depois agendar (veja "Como funciona").
7. Pra usar com um vault: apontar o `FINANCAS_CONFIG_DIR` pra uma pasta dentro dele (por exemplo `<vault>/pessoal/financeiro/config`). O `mes --gravar` e o `plano --gravar` escrevem na pasta-mãe dessa (`<vault>/pessoal/financeiro/`).

## Uso
```
.venv/Scripts/financas sync                        # 12 meses na primeira vez; depois, desde o último sync menos 35 dias
.venv/Scripts/financas status                      # saúde das conexões: status, dados, consentimento, Client Secret
.venv/Scripts/financas painel                      # quanto dá pra gastar até o fim do mês
.venv/Scripts/financas faturas                     # fatura fechada e próximas, por cartão, com o confirmado e o esperado de cada uma
.venv/Scripts/financas projecao [--meses 12] [--detalhe]   # mês a mês: entradas, saídas, limites, folga e acumulado
.venv/Scripts/financas fluxo [--ate 2027-01-31]           # saldo dia a dia, com o dia mais apertado
.venv/Scripts/financas simular "PS5" 3800 --parcelas 10 --data 2027-01-20   # e se? (não grava nada)
.venv/Scripts/financas simular "Academia" 100 --mensal --ate 2027-06
.venv/Scripts/financas simular "Freela" 800 --entrada --data 2027-03-10
.venv/Scripts/financas revisar <chave> <categoria> --nota "..."
.venv/Scripts/financas mes [YYYY-MM] [--gravar]        # resumo do mês em Markdown; --gravar escreve na nota do mês
.venv/Scripts/financas plano [--gravar]               # o planejamento.toml em Markdown; --gravar escreve no visao-geral.md
.venv/Scripts/financas confirmar "<item>" <YYYY-MM> [--cancelar]
.venv/Scripts/financas regra "<padrao>" <categoria> [--tipo entrada|saida] [--conta X] [--valor N] [--primeiro] [--testar]
.venv/Scripts/financas painel --json               # mesma coisa, pra outra ferramenta ler
.venv/Scripts/financas export --de 2026-11-01 --ate 2026-11-30   # relatório bruto antigo (Markdown e JSON)
```
Tudo que é gerado fica em `data/` (fora do git). As correções do `revisar` vão pro `revisoes.toml`, na pasta de configuração.

## Como o painel calcula
- **Período:** o mês do calendário. A bolsa é uma entrada prevista como as outras.
- **Livre no caixa:** saldo das contas + entradas que faltam no mês - saídas, assinaturas e gastos planejados que faltam - cartões - reserva que falta aplicar. Cartão normal entra inteiro (gasto no cartão desconta na hora). Cartão `legado` entra com a fatura que fecha dentro do mês (a fatura de novembro, que vence em 01/12, pesa em novembro).
- **Mês seguinte:** o livre de agora + tudo que está previsto pro mês seguinte.
- **Pode gastar:** o menor entre o livre no caixa, o que resta dos limites por categoria e o que sobra no fim do mês seguinte depois dos limites dele (gastar agora tira dos dois meses, e o seguinte precisa bancar o próprio dia a dia). Negativo vira "Sem margem: faltam R$ X".
- **Realizado:** item com padrão só conta como pago quando aparece no extrato, no sentido certo (entrada ou saída) e com o mesmo valor (ou dentro da `tolerancia` do item, de 0 a 1). Nada é dado como pago por suposição: item com dia que atrasa mais de 10 dias vira "não identificado" (saída continua contando; entrada deixa de contar no caixa). Gasto planejado sem padrão vira "não identificado" quando a data passa e continua contando até o `financas confirmar` (comprado no cartão, conta também na fatura: confirmar logo depois da compra ou usar padrão). Item sem dia fica pendente até aparecer. Pendência não some quando o mês vira: gasto planejado volta de qualquer mês até aparecer ou ser confirmado, e item fixo com `padrao` e `dia` volta do mês anterior (mais antigo que isso, vira ruído). Uma cobrança que cai até 10 dias depois da data do item, mesmo já no mês seguinte, ainda quita o item e fica fora dos limites do mês em que caiu. Cobrança de cartão pendente entra na fatura que está aberta hoje, não na que já fechou. Um Pix só que paga vários itens da mesma pessoa no mesmo dia (mesada + repasse) realiza todos. Cada transação paga um item só (ou um grupo do mesmo dia), e a que pagou um item do plano fica fora dos limites e da lista "a revisar".
- **A revisar:** sai em duas listas, gastos e entradas não planejadas. Entrada revisada com a categoria de um gasto abate esse gasto (reembolso da parte de alguém). Presente ou entrada extra: `Ignorar`, porque o dinheiro já está no saldo.
- **Regra nova:** `financas regra` mostra antes quais transações do histórico ela pegaria e quais já batem numa regra anterior (a primeira que bater vence). Sem `--primeiro`, ela vai pro fim do `categorias.toml`; com `--primeiro`, vai antes das outras. Não grava regra que não pega nada.
- **Reserva:** soma o saldo de todos os investimentos (a caixinha do Nubank aparece como CDB da Nu Financeira) e compara com o que o `[[reserva]]` pediu até o mês atual, mais o aporte do mês.
- **Confirmar:** `financas confirmar "<item>" <YYYY-MM>` marca um item como feito (`--cancelar` como cancelado). Grava no `revisoes.toml` e tira o item da conta daquele mês.
- **Faturas: confirmado e esperado:** o `painel` e o `faturas` mostram, pra cada fatura que vence até o fim do mês seguinte, o que já está lançado, o que o plano ainda espera nela e o total. O `faturas --json` sai como `{"cartoes": [...], "previsao": [...]}`, e o `painel --json` ganha a chave `faturas`.
- **"Dados de":** a hora em que o Pluggy atualizou os bancos pela última vez (o mais antigo dos três), não a hora do sync.
- **Categorias:** revisão manual > regras do `categorias.toml` > mapa das categorias do Pluggy. O que bate com um item planejado (bolsa, mesada, assinatura) não entra no gasto variável. O que não tem categoria vai pra "a revisar". No cartão `legado`, compra à vista conta como em qualquer cartão; parcela fica fora dos limites e da lista "a revisar", porque a projeção já soma as faturas dele (com todas as parcelas) por cima dos limites.
- **Parcelas deduzidas:** o Nubank só mostra cada parcela quando ela é lançada, e o Inter às vezes não manda as futuras de uma compra. A ferramenta deduz as que faltam pela parcela mais avançada que o banco mandou (`installmentNumber`/`totalInstallments`), com o mesmo valor, cada uma na fatura em que vai cair. Elas entram como gasto planejado no cartão, aparecem nas faturas como "esperado" com o rótulo "(parcela deduzida)" e somem sozinhas quando a parcela real chega, porque a dedução é refeita a cada comando. Fica de fora: compra estornada (crédito do mesmo valor depois da parcela), parcela que o banco mandou com outra descrição e fatura já fechada. O `status` e o painel avisam quais compras tiveram parcelas deduzidas. No cartão normal, a parcela conta quando o banco a lança (logo depois do fechamento anterior); no `legado`, no mês em que a fatura dela fecha.
- **Parcelas:** cada parcela conta no limite do mês em que vence a fatura dela, não na data da compra. Antecipação (várias parcelas da mesma compra na mesma fatura) fica fora dos limites: é dívida antiga paga antes, e já pesa no caixa pela fatura.

## Como a projeção calcula
- Começa da sobra no fim do mês atual (o livre no caixa do painel, menos o que resta dos limites do mês).
- Cada mês seguinte usa a mesma conta do "mês seguinte" do painel: entradas e saídas do planejamento ativas no mês, gastos planejados, fatura do cartão legado no mês em que fecha (as parcelas futuras vêm do Pluggy), reserva e limites.
- **Folga** = entradas - saídas - limites. **Acumulado** = sobra inicial + soma das folgas. O ponto mais baixo é o mês com o menor acumulado.
- Cartão normal não aparece nos meses futuros: ele já entra inteiro no caixa do mês atual, e o gasto novo é coberto pelos limites.

## Como o fluxo calcula
- Parte do saldo em conta de hoje e aplica, na data em que o dinheiro sai ou entra, tudo que está previsto: entradas, saídas, assinaturas, gastos planejados, reserva e faturas.
- Cartão sai no **vencimento** da fatura, numa linha só: o que já está lançado vem do Pluggy, e as assinaturas e os gastos planejados com `cartao` entram na fatura em que caem. Embaixo da linha, a fatura se abre em "já lançado no cartão" e em cada item esperado do plano.
- **Situação:** `confirmado` é o que já está no banco (saldo em conta, fatura lançada); `esperado` é o que vem do plano e ainda não aconteceu; `confirmado + esperado` é a fatura que tem as duas partes.
- No mesmo dia, as saídas vão antes das entradas, pra nunca esconder o ponto mais apertado.
- Item que um mês anterior deixou pendente entra no dia de hoje (ou na fatura aberta, se for no cartão).
- Não entra o dia a dia coberto pelos limites. Reserva: no `dia` do `[[reserva]]` (padrão: último dia do mês).

## Como a simulação calcula
- Aplica o cenário numa cópia do planejamento e compara a projeção antes e depois, mês a mês. Nada é gravado.
- Parcelado: cada parcela cai no vencimento da fatura do cartão (`--cartao`, padrão o primeiro em uso); os centavos do arredondamento vão na última.
- Veredito: "cabe" se o acumulado nunca fica negativo. "Não cabe" só quando o cenário leva algum mês abaixo de zero (ou mais fundo). Se o plano já era negativo sem o cenário, avisa sem culpar o cenário.

## Notas do vault
- `financas mes --gravar` escreve o resumo do mês (fixos e situação, entradas, gasto por categoria, faturas, pendências) em `YYYY-MM.md`, na pasta-mãe do `FINANCAS_CONFIG_DIR`.
- `financas plano --gravar` faz o mesmo com o plano (entradas, saídas, assinaturas, cartões, reserva, limites, gastos planejados) no `visao-geral.md`: o TOML é a fonte, a nota só mostra.
- Só o trecho entre `<!-- financas:inicio ... -->` e `<!-- financas:fim -->` é reescrito; o resto da nota (contexto, decisões) fica intacto. Sem marcadores, o bloco entra logo abaixo do título. Marcador quebrado ou repetido: o comando recusa em vez de adivinhar.

## Validação
Os TOMLs são validados ao carregar: seção ou campo desconhecido (erro de digitação), campo obrigatório faltando, mês fora de `YYYY-MM`, dia fora de 1 a 31, valor que não é positivo e regex inválida. Os erros saem todos juntos, com o arquivo e o item (`[[saida]] nº 2 ("Academia")`).

## Testes
```
.venv/Scripts/python.exe -m pytest
```

## Notas
- Transações via `GET /v2/transactions` (cursor). O `/transactions` antigo retorna 410 pra aplicações novas.
- `billForecastDate` é o mês do fechamento: quando o cartão vence antes do dia em que fecha (ex.: fecha 24, vence 1), a fatura vence no mês seguinte. Depois que a fatura fecha, ele deixa de ser confiável; aí vale o `billId` de cada compra (ver `docs/dados-do-pluggy.md`).
- **Conferência das faturas:** o `status` e o painel conferem a última fatura fechada de cada cartão com o total que o banco informa, pelo saldo corrido (fatura anterior + tudo o que tem o `billId` dela). Diferença acima de R$ 1 vira aviso, dizendo quanto falta ou sobra nos dados. Fatura com compra gravada antes de o `billId` ser guardado não é conferida, porque não dá pra saber se ela está completa.
- Transação pendente pode mudar de id quando é lançada; por isso o sync reescreve a janela inteira de cada conta.
- A autorização do Meu Pluggy vale 1 ano. O Client Secret vale 180 dias (informe a validade em `PLUGGY_SECRET_EXPIRES_AT`). O Meu Pluggy atualiza os dados a cada 24h. O `status` e o topo do painel avisam 30 dias antes de vencer, com conexão quebrada ou com dados de mais de 48h.
- Chamadas ao Pluggy são repetidas até 3 vezes (espera de 1s e 2s) em 429, 5xx e falha de rede.
- O banco local tem versão de schema (`schema_version` na tabela `meta`) e migra sozinho ao abrir. Cada transação guarda o JSON bruto do Pluggy (coluna `raw`), pra reprocessar sem resync.

## Limitações conhecidas
Achadas no uso real e ainda abertas. A regra do projeto: toda lacuna de dado que o Open Finance poderia responder vira melhoria, com teste.
- **Compra parcelada que o Open Finance não manda nunca fica de fora da previsão.** Se nenhuma parcela chega pela API, não há de onde deduzir as futuras. A conferência acusa a diferença quando a fatura fecha, mas só a fatura (o PDF) diz o que era.

## Privacidade
- Credenciais (`.env`), o banco local (`data/`) e os TOMLs com o plano e as regras ficam fora do git. Os `.example` mostram o formato com dados fictícios.
- Os testes usam só nomes e valores fictícios. A trava é o `tests/test_privacidade.py`: ele lê uma lista de padrões proibidos de `.dados-pessoais` (uma regex por linha, também fora do git) e falha se algum arquivo versionado tiver um deles. Sem o arquivo, o teste é pulado. Vale criar o seu com seus nomes, os de quem te manda Pix, os finais dos cartões e o que mais não deve sair da sua máquina.
