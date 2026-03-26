# Cakto Mini Split Engine (Backend Senior)

## Case / Resumo

Foi implementada uma API pequena em **Django + Django REST Framework** que simula o core de pagamentos para infoprodutos:

- cálcula **taxa da plataforma** (PIX 0% ou CARD com regra por número de parcelas)
- aplica **split de recebedores** sobre o valor **líquido** com distribuição **exata em centavos**
- persiste um pagamento `captured`
- gera `ledger_entries` (auditabilidade por recebedor)
- registra um evento de **outbox** do tipo `payment_captured` em estado `pending`
- suporta **idempotência** via header `Idempotency-Key` e protege concorrência por lock na linha

## Requisitos do desafio (o que foi atendido)

| Requisito | Status |
|---|---|
| `POST /api/v1/payments` | OK |
| Header `Idempotency-Key` (obrigatório) | OK |
| Validação minímas (BRL, amount > 0, splits somam 100, PIX não tem installments) | OK |
| Precisão de centavos e regra de arredondamento explícita | OK |
| Ledger e Outbox persistidos | OK |
| Idempotência: mesma chave/payload não duplica | OK |
| Idempotência: mesma chave/payload diferente retorna 409 | OK |
| `POST /api/v1/checkout/quote` (não persiste) | OK (opcional) |
| Testes automatizados | OK (pytest) |

### Componentes

- `app/services/split_calculator.py`: lógica core de cálculo (fee + split)
- `app/models.py`:
  - `Payment`: valores gross/fee/net e metadados
  - `LedgerEntry`: linhas por recebedor (ordem preservada por `sequence`)
  - `OutboxEvent`: evento `payment_captured` com `status=pending`
  - `IdempotencyKey`: vincula `Idempotency-Key` + hash do payload ao `Payment`
- `app/api/views.py` (DRF):
  - `PaymentsView`: valida, calcula, persiste e retorna
  - `CheckoutQuoteView`: calcula e retorna sem persistir
- `app/management/commands/publish_outbox.py`:
  - simula o worker de publicação do outbox marcando `pending -> published`

## Precisão financeira e arredondamento

A implementação evita erros de ponto flutuante:

1. **Representação monetária**: todas as contas são convertidas para **centavos inteiros** (`int`).
2. **Fee da plataforma (CARD)**:
   - regra em basis points (1 bp = 0.01%)
   - conversão para centavos com **half-up financeiro**:
     - `fee_cents = floor((gross_cents * fee_bps + 5000) / 10000)`
3. **Split**:
   - aplicado sobre o **liquído** (`net_cents`)
   - para cada recebedor:
     - `base_i = (net_cents * percent_i) // 100`
     - sobras (resto) são tratadas pela regra do centavo:
       - `remaining = net_cents - sum(base_i)`
       - distribuir os `remaining` centavos aos maiores remainders (empate por ordem do payload)
   - isso garante invariantes:
     - `sum(receivables) == net_cents` exatamente

## Idempotência, auditoria e concorrência (locks)

Filas são comuns em pagamentos para reprocessar/retentar entregas, mas **fila não elimina duplicidade por si só**. A defesa em profundidade usada aqui:

1. **Idempotência na borda (HTTP + DB)**:
   - header `Idempotency-Key` obrigatório em `/payments`
   - persistido em `IdempotencyKey` com `payload_hash = sha256(payload normalizado)`
   - mesma chave + mesmo payload: retorna o mesmo `payment_id` (sem duplicar ledger/outbox)
   - mesma chave + payload diferente: retorna `409 Conflict`
2. **Transação atômica**:
   - `Payment`, `LedgerEntry` e `OutboxEvent` são gravados dentro de `transaction.atomic()`.
3. **Lock por chave de idempotência**:
   - dentro do mesmo `atomic()`, a linha de `IdempotencyKey` e consultada com `select_for_update()`
   - isso serializa requests concorrentes com a mesma `Idempotency-Key`, evitando estados intermediários visíveis a outros requests.
4. **Outbox**:
   - evento `payment_captured` e gravado como `pending` na mesma transação do pagamento.
   - em seguida, um worker (simulado por comando) transforma `pending -> published`.

## Contratos da API

### `POST /api/v1/payments`

Header:

- `Idempotency-Key` (obrigatório)

Body:

```json
{
  "amount": "297.00",
  "currency": "BRL",
  "payment_method": "card",
  "installments": 3,
  "splits": [
    { "recipient_id": "producer_1", "role": "producer", "percent": 70 },
    { "recipient_id": "affiliate_9", "role": "affiliate", "percent": 30 }
  ]
}
```

Response (valores monetários podem vir como string no JSON por causa do `DecimalField` do DRF):

```json
{
  "payment_id": "pmt_123456789abc",
  "status": "captured",
  "gross_amount": "297.00",
  "platform_fee_amount": "26.70",
  "net_amount": "270.30",
  "receivables": [
    { "recipient_id": "producer_1", "role": "producer", "amount": "189.21" },
    { "recipient_id": "affiliate_9", "role": "affiliate", "amount": "81.09" }
  ],
  "outbox_event": { "type": "payment_captured", "status": "pending" }
}
```

### `POST /api/v1/checkout/quote` (opcional)

Mesmo body do `/payments`, mas não persiste nada; apenas retorna os valores calculados.

## Estrutura do repositório

```text
cakto-mini-split-engine/
  README.md
  requirements.txt
  manage.py
  pytest.ini
  cakto_mini_split_engine/           # projeto Django
  app/
    models.py
    api/
      serializers.py
      views.py
      urls.py
    services/
      split_calculator.py
    migrations/
    management/
      commands/
        publish_outbox.py
    tests/
      test_payments.py
      test_publish_outbox.py
```

## Como testar local (runbook)

1. Instalar dependências:
   ```bash
   pip install -r requirements.txt
   ```
2. Rodar migrações:
   ```bash
   python manage.py migrate
   ```
3. Rodar servidor:
   ```bash
   python manage.py runserver
   ```
   A API fica em `http://127.0.0.1:8000`.
4. Rodar testes:
   ```bash
   pytest
   ```
5. Exemplo de chamadas (curl):
   ```bash
   curl -X POST http://127.0.0.1:8000/api/v1/payments \
     -H "Content-Type: application/json" \
     -H "Idempotency-Key: test-001" \
     -d "{\"amount\":\"297.00\",\"currency\":\"BRL\",\"payment_method\":\"card\",\"installments\":3,\"splits\":[{\"recipient_id\":\"producer_1\",\"role\":\"producer\",\"percent\":70},{\"recipient_id\":\"affiliate_9\",\"role\":\"affiliate\",\"percent\":30}]}"
   ```

Depois de criar pagamentos, para simular o worker:

```bash
python manage.py publish_outbox
```

## Nota sobre uso de IA

Eu utilizei IA como assistente para rascunhar o `README.md`, além dos testes e para ajudar a estruturar e explicar a lógica core de cálculo (fee e split), idempotência e outbox, além de ter utilizado para a criação do postman_collection.json com os use cases de testes para o projeto.

