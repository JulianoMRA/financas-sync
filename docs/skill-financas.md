# Exemplo: skill do Claude Code

Esta é a skill que liga o financas-sync ao Claude Code dentro do vault. Ela fica em `<vault>/.claude/skills/financas/SKILL.md`. Os caminhos e nomes abaixo são genéricos; ajuste pro seu vault.

A ideia central: o Claude nunca faz conta de cabeça sobre dinheiro. Toda resposta sai de um comando, e toda mudança de plano vira edição do TOML.

---

```markdown
---
name: financas
description: Responde qualquer pergunta de dinheiro com os números do financas-sync (Open Finance), nunca com conta à mão. Use quando o usuário perguntar "quanto posso gastar?", "como estão as finanças?", "dá pra comprar X?", "e se eu parcelar Y?", "como fica o mês que vem?", "fecha o mês", "revisa os gastos", ou quando um gasto, entrada, assinatura ou mudança de renda precisar entrar no plano.
---

# Skill: /financas

> Regra de ouro: número sai de comando, não de conta à mão. O plano mora em
> `pessoal/financeiro/config/planejamento.toml`; os dados reais vêm do Pluggy;
> o vault explica e decide.

## Setup
- Repositório: `<caminho>/financas-sync`. Rodar sempre `.venv/Scripts/financas <comando>` a partir dele.
- Toda saída tem `--json` (exceto `mes --gravar` e `plano --gravar`): prefira o JSON pra ler e o texto pra mostrar.

## Fluxo

### 1. Saúde e dados frescos
1. `financas status`. Se houver alerta (conexão quebrada, consentimento ou Client Secret vencendo), avisar em 1 linha antes de tudo.
2. O `sync` roda sozinho a cada 6h. O "dados de" é a hora do refresh do Meu Pluggy (a cada 24h), não a do sync. Se tiver mais de 24h, conferir o agendamento e rodar `financas sync` à mão.

### 2. Responder pelo comando certo
| Pergunta | Comando |
|---|---|
| Quanto posso gastar? Como está o mês? | `financas painel` |
| Faturas dos cartões | `financas faturas` |
| Como ficam os próximos meses? | `financas projecao` |
| Vou ficar no vermelho em algum dia? | `financas fluxo --ate YYYY-MM-DD` |
| Dá pra comprar X? E se parcelar? | `financas simular "X" VALOR [--parcelas N] [--data YYYY-MM-DD]` |

Responder curto: o número, o porquê em 1 frase e o risco (dia mais apertado, mês negativo).
Fatura ou dia do fluxo: sempre separar o confirmado (já lançado no banco) do esperado (vem do plano).
Simulação não grava nada: se o usuário decidir comprar, aí sim entra no plano.

### 3. Mudou algo no plano? Editar o TOML, nunca a tabela da nota
- Renda, saída fixa, assinatura, reserva, limite, cartão ou gasto planejado: editar o `planejamento.toml`.
- Depois: `financas plano --gravar`. Se o TOML tiver erro, o comando aponta o item.
- Contexto que o TOML não guarda (o porquê, um acordo com alguém) vai na nota, fora dos marcadores.

### 4. Pendências do painel, na hora
- **Fatura que não fecha** (aviso do `status`): ler o PDF da fatura (o banco costuma mandar por e-mail no fechamento), achar o lançamento que falta ou sobra e só então perguntar ao usuário.
- **Não identificado** (passou da data e não apareceu no extrato): perguntar o que houve e rodar `financas confirmar "<item>" YYYY-MM` (ou `--cancelar`). O mês é o da data do item, que pode ser um mês anterior: pendência não some na virada.
- **A revisar: gastos**: propor a categoria e rodar `financas revisar <chave> <categoria> --nota "..."`.
- **Entradas não planejadas**: reembolso (alguém pagou a parte dele) vai com a categoria do gasto, que ele abate; presente ou extra vai como `Ignorar`.
- Mesma coisa se repetindo: propor regra com `financas regra "<padrao>" <categoria> --testar`, mostrar a prévia e só gravar com o sim do usuário.

### 5. Fechar o mês
- `financas mes YYYY-MM --gravar` escreve o resumo entre os marcadores da nota do mês.

## Regras
- Nunca afirmar saldo, fatura ou "quanto posso gastar" sem ter rodado o comando na sessão.
- Nunca editar o bloco entre `<!-- financas:inicio -->` e `<!-- financas:fim -->`: ele é reescrito pelo comando.
- Gasto ou entrada real não se lança à mão: vem do banco. À mão só o que o banco não vê (dinheiro em espécie, combinado futuro), como item do plano.
- Dado antes de pergunta: antes de pedir pro usuário conferir algo no app do banco, consultar os dados (`--json` ou o banco local, só leitura). Se o dado existe e a ferramenta não mostra, isso vira melhoria da ferramenta, com teste.
```
