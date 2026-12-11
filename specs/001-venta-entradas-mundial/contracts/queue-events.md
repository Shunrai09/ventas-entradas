# Contrato de eventos de la cola

**Funcionalidad**: [../spec.md](../spec.md) | **Plan**: [../plan.md](../plan.md) | **Decisiones**:
[research R12 y R13](../research.md#r12-compra-asíncrona-reintentos-dlq-y-reembolsos)

## Colas

| Cola | Uso | Configuración (SAM) |
|---|---|---|
| `payments` | Cobros y reembolsos | Estándar (no FIFO); `VisibilityTimeout` 180 s (6 × 30 s de timeout del consumidor); `RedrivePolicy` con `maxReceiveCount` 3 hacia `payments-dlq`; retención 4 días |
| `payments-dlq` | Mensajes agotados | Retención 14 días; alarma con `ApproximateNumberOfMessagesVisible > 0` |

En local se usa ElasticMQ ([infra/elasticmq.conf](../../../infra/elasticmq.conf)) con las mismas
colas y la misma redirección. La URL se configura con
`SQS_ENDPOINT_URL` y `PAYMENTS_QUEUE_URL`.

## Productor: relé del outbox

- Solo publica el relé del outbox, desde el ticker. Ningún endpoint publica directamente
  (Principio III).
- La entrega es **al menos una vez**: el mismo evento puede llegar más de una vez y en cualquier
  orden.
- **Atributos del mensaje**:

| Atributo | Tipo | Valor |
|---|---|---|
| `event_type` | String | `purchase.requested` o `refund.requested` |
| `correlation_id` | String | El de la petición que originó el evento (Principio VI) |

## Formato común del cuerpo (JSON)

| Campo | Tipo | Descripción |
|---|---|---|
| `event_id` | uuid | `outbox.event_id`; traza un mismo evento a través de sus reentregas |
| `event_type` | string | Igual al atributo |
| `occurred_at` | date-time | `outbox.created_at` (RFC 3339, UTC) |
| `correlation_id` | string | Igual al atributo |
| `data` | object | Según el tipo |

El cuerpo **nunca** incluye `payment_token` ni otros datos de pago: el consumidor los lee de la
base.

## `purchase.requested`

Se emite en la misma transacción que crea la compra `PENDING`.

| Campo de `data` | Tipo | Descripción |
|---|---|---|
| `purchase_id` | uuid | Compra a cobrar |
| `reservation_id` | uuid | Reserva asociada |

**Efecto en el consumidor**:

1. Si la compra ya no está `PENDING`, el mensaje termina con éxito sin hacer nada (idempotencia
   por transición condicional).
2. Si sigue `PENDING`, marca `payment_attempted` en una transacción corta.
3. Cobra en la pasarela con clave de idempotencia `purchase_id`, sin transacción abierta.
4. Aplica el resultado en una transacción: `CONFIRMED`; `EXPIRED` con un reembolso pendiente;
   o `REJECTED`, en cuyo caso la reserva sigue `ACTIVE`.

## `refund.requested`

Se emite cuando una compra termina `EXPIRED` con el cobro aprobado, o cuando el ticker vence una
compra `PENDING` con un intento de cobro de resultado incierto.

| Campo de `data` | Tipo | Descripción |
|---|---|---|
| `purchase_id` | uuid | Compra a revertir |
| `reason` | `APPROVED_AFTER_EXPIRY` \| `UNCERTAIN_CHARGE` | Motivo |

**Efecto en el consumidor**:

1. Si `refund_status` no es `PENDING`, el mensaje termina con éxito sin hacer nada.
2. Revierte en la pasarela con clave de idempotencia `refund:{purchase_id}`. Revertir un cobro
   inexistente no tiene efecto.
3. Fija `refund_status = REFUNDED`.

## Semántica del consumidor

| Aspecto | Regla |
|---|---|
| Origen del evento | Mapeo de origen de eventos de SQS: `BatchSize` 1, `MaximumConcurrency` 30, `FunctionResponseTypes: [ReportBatchItemFailures]` |
| Fallas transitorias (timeout, conexión, 5xx) | Reintento en el proceso con esperas de 1, 2 y 4 s (máximo 3 reintentos). Si se agotan, el mensaje se reporta como fallido y SQS lo reentrega después del `VisibilityTimeout`. |
| Errores de negocio (rechazo de la pasarela) | No se reintentan: se aplica el resultado y el mensaje termina con éxito |
| Mensaje inválido (no cumple el contrato) | Se registra con su `correlation_id` y se reporta como fallido; tras 3 recepciones va a la DLQ |
| Duplicados | Inocuos: las transiciones condicionales (`WHERE status = 'PENDING'`, `WHERE refund_status = 'PENDING'`) y la clave de idempotencia de la pasarela garantizan un solo efecto (Principio III) |
| Orden | No se requiere: cada evento valida el estado actual antes de actuar |
| Trazabilidad | El consumidor registra `correlation_id`, `event_id` y `purchase_id` en cada línea de log |

## Reprocesar la DLQ

Los mensajes de `payments-dlq` se pueden volver a enviar a `payments` con el *redrive* de SQS una
vez corregida la causa. Como el consumidor es idempotente, reprocesar no duplica cobros ni
reembolsos.
