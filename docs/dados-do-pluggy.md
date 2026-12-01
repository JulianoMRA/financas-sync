# O que aprendemos sobre os dados do Pluggy

Notas de uso real com três bancos (um banco tradicional, Inter e Nubank) conectados pelo Meu Pluggy. Nem tudo está na documentação oficial, e algumas coisas mudam de banco pra banco.

## Conexão
- O Meu Pluggy é gratuito pra uso pessoal (até 5 conexões). Cada banco conectado vira um item; o `itemId` de cada um vai no `.env`.
- A autorização vale 1 ano. O Client Secret vale 180 dias e não avisa sozinho: guarde a validade em `PLUGGY_SECRET_EXPIRES_AT`.
- O Meu Pluggy atualiza os dados uma vez a cada 24 horas, e não dá pra forçar. O "dados de" do painel é a hora dessa atualização, não a do sync. Sincronizar mais vezes só pega a atualização mais cedo.
- Transações vêm de `GET /v2/transactions`, com cursor. O `/transactions` antigo responde 410 pra aplicações novas.

## Sinais e valores
- Na conta, negativo é saída. No cartão, positivo é compra e negativo é pagamento ou estorno.
- O `balance` do cartão é o limite usado, incluindo parcelas futuras. Não é a fatura.
- Compra internacional: o `amount` vem na moeda da compra. O valor em reais está no `amountInAccountCurrency`, quando o `currencyCode` não é BRL. O IOF chega como transação separada no dia seguinte.
- Transação pendente pode mudar de id quando é lançada. Por isso o sync reescreve a janela inteira de cada conta.

## Faturas
- `creditCardMetadata.billForecastDate` é o mês do **fechamento** da fatura. Com fechamento no dia 24 e vencimento no dia 1, a fatura "de novembro" vence em 1º de dezembro.
- O pagamento da fatura anterior aparece com o `billForecastDate` da fatura nova: descontar antes de somar a fatura aberta.
- Quem adianta pagamento de fatura vê o total líquido. Antes de tirar conclusão sobre gasto a partir do valor da fatura, conferir se houve adiantamento.
- **O `billForecastDate` não é confiável depois que a fatura fecha.** No Inter, as compras das faturas antigas vêm marcadas com o mês do **vencimento**, e as da fatura fechada mais recente, com o do fechamento. Resultado: duas faturas seguidas aparecem com o mesmo mês, e a soma das "marcadas" passa muito do total do banco.
- **O vínculo certo é o `creditCardMetadata.billId`**, que vem em toda compra já lançada (a da fatura aberta vem sem). A ferramenta guarda esse campo e, quando a fatura é conhecida, usa o fechamento dela como mês da compra.
- **O total da fatura fechada é um saldo corrido:** total da fatura anterior + tudo o que tem o `billId` dela (compras e créditos positivos e negativos, e os pagamentos feitos no período, negativos). Vale nos dois bancos. Só a soma das compras não fecha quando há pagamento adiantado ou sobra da fatura anterior.
- **O Open Finance pode não mandar uma compra parcelada inteira.** Já vimos uma compra em 12x de que nenhuma parcela veio pela API, nem as já lançadas; a diferença só apareceu comparando o total da fatura com os lançamentos. Como não há parcela nenhuma, a dedução de parcelas não tem de onde partir.

## Parcelas
- `installmentNumber` e `totalInstallments` dizem qual parcela é.
- **Nubank:** só mostra cada parcela quando ela é lançada, no dia do fechamento. As futuras não existem na API.
- **Inter:** costuma trazer as parcelas futuras (datadas com a data da compra e marcadas pra fatura em que vão cair), mas não sempre. Já vimos uma compra em 12x em que só a 1/12 apareceu.
- Antecipação no Nubank: as parcelas antecipadas entram uma a uma na fatura atual, com os descontos de antecipação como créditos separados.
- Estorno de compra parcelada também vem parcelado: cada parcela estornada anula a parcela correspondente.
- A "data da compra" (`creditCardMetadata.purchaseDate`) de uma parcela já lançada costuma ser a data do lançamento dela, não a da compra original. Não serve pra agrupar as parcelas de uma compra: o que funciona é a descrição sem o "k/N", o total de parcelas e a fatura mais recente em que a compra aparece.
- A mesma compra pode vir com descrições diferentes de uma parcela pra outra (por exemplo, `Parcelamento de Compra` e `Parcelamento de Compra "Nome da loja"`).
- Por isso a ferramenta deduz as parcelas que faltam (módulo `installments`) em vez de confiar que o banco mandou todas.

## Categorias e contraparte
- O Pluggy categoriza em inglês ("Eating out", "Shopping", "Transfers"...). Algumas categorias são genéricas demais pra decidir sozinho ("Transfers", "Donations", "Digital services") e vão pra revisão.
- Em Pix, o nome de quem paga ou recebe vem em `paymentData` e é o que as regras usam pra reconhecer mesada, reembolso ou salário.
- Muitas compras no cartão não trazem nome de loja nem CNPJ. Intermediários de pagamento (gateways) aparecem com o nome do intermediário; só o dono do cartão sabe o que foi.

## Investimentos
- Caixinhas do Nubank aparecem como investimento `FIXED_INCOME` / CDB. Na conta, o resgate aparece como "Resgate RDB". Nas movimentações, `BUY` é aplicação e `SELL` é resgate.
