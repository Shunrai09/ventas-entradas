# Arquitectura

Resumen de [plan.md](../specs/001-venta-entradas-mundial/plan.md) y
[data-model.md](../specs/001-venta-entradas-mundial/data-model.md). Las decisiones, con sus
alternativas descartadas, están en
[research.md](../specs/001-venta-entradas-mundial/research.md) (R1 a R26).

## Componentes

```mermaid
flowchart LR
    C[Cliente / aficionado] --> WAF[AWS WAF<br/>límite por usuario e IP]
    WAF --> APIGW[API Gateway REST<br/>throttling por ruta · X-Ray]
    APIGW --> API[Lambda API<br/>FastAPI + Mangum]
    API --> PROXY[RDS Proxy]
    TICK[Lambda ticker<br/>bucle de 1 s] --> PROXY
    CONS[Lambda consumidor<br/>de pagos] --> PROXY
    PROXY --> PG[(PostgreSQL<br/>inventario · sala · outbox)]
    TICK -- relé del outbox --> SQS[[SQS payments]]
    SQS -- BatchSize 1 · MaxConc 30 --> CONS
    SQS -. maxReceiveCount 3 .-> DLQ[[payments-dlq]]
    CONS --> PAY[Pasarela de pago<br/>simulada]
    EB[EventBridge<br/>cada minuto] --> TICK
    API & TICK & CONS --> CW[CloudWatch<br/>logs · métricas EMF · alarmas]
```

| Componente | Responsabilidad |
|---|---|
| AWS WAF | Límite por usuario (encabezado `Authorization`) y por IP (FR-027) |
| API Gateway REST | Throttling por etapa y por ruta, 429 como Problem Details con `Retry-After`, CORS, X-Ray |
| Lambda API | Endpoints de [contracts/http-api.md](../specs/001-venta-entradas-mundial/contracts/http-api.md): JWT, roles y dueño, idempotencia, ingreso, apartado, confirmación y lecturas proyectadas |
| Lambda ticker | Cada segundo: ciclo de admisión, vencimiento de reservas y compras (con conciliación de cobros), relé del outbox y limpieza de claves de idempotencia |
| Lambda consumidor | `purchase.requested` y `refund.requested`, con reintentos de 1, 2 y 4 s; `batchItemFailures` |
| SQS `payments` y DLQ | Amortigua el pico de cobros; aísla los mensajes agotados tras 3 recepciones |
| RDS Proxy | Multiplexa las conexiones de cientos de contenedores |
| PostgreSQL | Única fuente de verdad; garantía final de todas las invariantes |

En local, `docker compose` reemplaza cada pieza: `api` (uvicorn), `ticker` (bucle de 1 s),
`payments-consumer` (sondeo de ElasticMQ que invoca el mismo handler que la Lambda), `sqs`
(ElasticMQ) y `db` (PostgreSQL 16). No hay WAF ni API Gateway.

## Capas del código

```text
routers/       HTTP: valida, autentica y llama a services. Nunca toca la base.
services/      Reglas de negocio y límites de transacción. Sin FastAPI ni psycopg.
repositories/  Solo SQL parametrizado. Traduce errores de psycopg (LockBusy, UniqueConflict).
schemas/       Pydantic v2 con extra="forbid".
integrations/  Pasarela simulada y cliente de SQS.
handlers/      Lambdas delgadas: api.py (Mangum), ticker.py, payments_consumer.py.
```

`tests/unit/test_architecture.py` verifica estas reglas en cada corrida (Principio VII).

## Entidades

```mermaid
erDiagram
    matches ||--o{ zones : tiene
    matches ||--o{ seats : tiene
    zones ||--o{ seats : agrupa
    matches ||--|| waiting_rooms : tiene
    waiting_rooms ||--o{ turns : ordena
    turns |o--o| reservations : "usa su acceso para"
    matches ||--o{ reservations : tiene
    reservations ||--|{ reservation_seats : incluye
    seats ||--o{ reservation_seats : "apartado en"
    reservations ||--o{ purchases : "se paga con"
    purchases ||--o{ tickets : emite
    seats ||--o| tickets : "vendido como"
```

Más `idempotency_keys` (clave, dueño, operación, hash del cuerpo y recibo) y `outbox` (eventos hacia
SQS). Las restricciones que garantizan la cero sobreventa, en la base y no en la aplicación:

- `tickets UNIQUE (match_id, seat_id)`: un asiento se vende una sola vez.
- `reservations_one_active_uq`: una reserva `ACTIVE` por aficionado y partido.
- `purchases_one_open_uq` (`WHERE status <> 'REJECTED'`): una compra en curso o confirmada por
  reserva.
- `turns_one_current_uq`: un turno vigente por aficionado y partido.
- `seats_state_ck`: un asiento `HELD` tiene reserva y vencimiento; uno `AVAILABLE`, ninguno.

## Máquinas de estados

```mermaid
stateDiagram-v2
    direction LR
    state "Turno" as T {
        [*] --> WAITING: POST turns
        WAITING --> ADMITTED: ciclo de admisión
        ADMITTED --> ENDED: ACCESS_EXPIRED · PURCHASED · RESERVATION_EXPIRED
    }
    state "Reserva" as R {
        [*] --> ACTIVE: apartar (expires_at = now() + 300 s)
        ACTIVE --> CONFIRMED: pago aprobado y vigente
        ACTIVE --> EXPIRED: expires_at <= now()
    }
    state "Compra" as P {
        [*] --> PENDING: POST purchases (202)
        PENDING --> CONFIRMED: aprobado y vigente
        PENDING --> REJECTED: rechazado (la reserva sigue ACTIVE)
        PENDING --> EXPIRED: la reserva venció (reembolso si hubo cobro)
    }
```

Una reserva `ACTIVE` con `expires_at <= now()` se muestra como `EXPIRED` aunque el ticker todavía
no la haya persistido; lo mismo vale para una compra `PENDING` cuya reserva venció y para un turno
cuyo acceso venció. El tiempo siempre lo decide `now()` de PostgreSQL.

## Secuencia de una compra

```mermaid
sequenceDiagram
    autonumber
    participant F as Aficionado
    participant A as API
    participant DB as PostgreSQL
    participant T as Ticker
    participant Q as SQS payments
    participant P as Consumidor
    participant G as Pasarela
    F->>A: POST /v1/matches/{id}/turns (Idempotency-Key)
    A->>DB: inserta turno WAITING (queue_number)
    A-->>F: 201 Location + Retry-After
    T->>DB: ciclo de admisión (bloqueo de la sala)
    F->>A: GET turno
    A-->>F: ADMITTED, access_expires_at
    F->>A: POST /v1/matches/{id}/reservations (1 a 4 asientos)
    A->>DB: TX: turno, acceso, NOWAIT asientos, reserva, HELD
    A-->>F: 201 recibo + Location
    F->>A: POST /v1/reservations/{id}/purchases (payment_token)
    A->>DB: TX: reserva vigente, compra PENDING + outbox
    A-->>F: 202 Location
    T->>DB: reclama outbox (SKIP LOCKED)
    T->>Q: SendMessageBatch purchase.requested
    Q->>P: mensaje
    P->>G: cobro fuera de la transacción (clave = purchase_id)
    P->>DB: TX: CONFIRMED, tickets, asientos SOLD
    T->>DB: turno ENDED (PURCHASED) y admite al siguiente
    F->>A: GET /v1/purchases/{id}
    A-->>F: CONFIRMED
```

## Orden de bloqueo

**`waiting_rooms` → `turns` → `reservations` → `purchases` → `seats` (por `id` ascendente) →
`tickets`**

| Operación | Bloquea |
|---|---|
| Ingresar a la sala | Inserta en `turns` e `idempotency_keys`. La FK toma `FOR KEY SHARE` sobre la sala, que no choca con el ciclo de admisión. |
| Ciclo de admisión | `waiting_rooms` con `FOR NO KEY UPDATE` (serializa los ciclos sin frenar los ingresos) → turnos admitidos y los primeros en espera |
| Apartar | Turno propio (`FOR UPDATE`) → reserva propia vencida → asientos con `FOR UPDATE NOWAIT` en orden de `id` |
| Confirmar compra | Reserva (`FOR UPDATE`) → inserta compra y outbox |
| Aplicar el pago | Reserva → compra → asientos → inserta entradas |
| Vencimientos del ticker | Reservas o compras con `SKIP LOCKED`, en lotes → asientos |

Ninguna transacción hace llamadas de red: el cobro y la publicación en SQS ocurren fuera, y los
eventos salen por el outbox.
