# Modelo de datos (Fase 1): Venta de entradas con sala de espera virtual

**Funcionalidad**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md) | **Decisiones**:
[research.md](./research.md)

PostgreSQL 15+. Todas las columnas de tiempo son `timestamptz` y toda decisión basada en tiempo usa
`now()` de la base (Principio I). Los montos son `NUMERIC(12,2)`. Los identificadores de recursos
públicos son `uuid` aleatorios; los de orden interno son `bigint` de identidad. Cada índice indica
el patrón de acceso que lo justifica.

## Diagrama entidad-relación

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

La reserva **no** referencia al turno; es el turno el que guarda `reservation_id`. Así la reserva no
depende de la sala, y el fin del turno sí puede depender de la reserva (Principio IX). `outbox` e
`idempotency_keys` son tablas técnicas sin relaciones declaradas.

## Tablas

### `matches`: partido

| Columna | Tipo | Reglas |
|---|---|---|
| `id` | uuid PK | |
| `name` | text | NOT NULL |
| `venue` | text | NOT NULL |
| `starts_at` | timestamptz | NOT NULL |

Datos iniciales; administrar el catálogo queda fuera de alcance.

### `zones`: zona con precio

| Columna | Tipo | Reglas |
|---|---|---|
| `id` | uuid PK | |
| `match_id` | uuid FK → matches | NOT NULL |
| `name` | text | NOT NULL; `UNIQUE (match_id, name)`: resuelve la zona por nombre al apartar |
| `price` | numeric(12,2) | NOT NULL, `CHECK (price >= 0)` |

### `seats`: asiento

| Columna | Tipo | Reglas |
|---|---|---|
| `id` | bigint identidad PK | Orden determinista de bloqueo (Principio I) |
| `match_id` | uuid FK → matches | NOT NULL |
| `zone_id` | uuid FK → zones | NOT NULL |
| `row_label` | text | NOT NULL |
| `seat_number` | integer | NOT NULL, `CHECK (seat_number > 0)` |
| `status` | text | NOT NULL, `CHECK (status IN ('AVAILABLE','HELD','SOLD'))` |
| `reservation_id` | uuid FK → reservations | Presente solo si está `HELD` o `SOLD` |
| `hold_expires_at` | timestamptz | Presente solo si está `HELD`; copia de `reservations.expires_at` |

- `UNIQUE (match_id, zone_id, row_label, seat_number)`: es el índice con el que se resuelven los
  asientos pedidos por zona, fila y número (FR-001).
- `CHECK` de coherencia: `AVAILABLE` ⇒ `reservation_id` y `hold_expires_at` nulos; `HELD` ⇒ ambos
  presentes; `SOLD` ⇒ `reservation_id` presente y `hold_expires_at` nulo.
- **Disponible** = `status = 'AVAILABLE' OR (status = 'HELD' AND hold_expires_at <= now())`. La
  disponibilidad se deriva del tiempo, sin depender del ticker (FR-024, SC-003). `hold_expires_at`
  se copia en el asiento para evaluar ese predicado sin unir con `reservations` dentro del bloqueo.
- Índice parcial `(hold_expires_at) WHERE status = 'HELD'`: el ticker encuentra los apartados
  vencidos para devolverlos a `AVAILABLE`.

### `waiting_rooms`: sala de espera (una por partido)

| Columna | Tipo | Reglas |
|---|---|---|
| `match_id` | uuid PK, FK → matches | |
| `capacity` | integer | NOT NULL, `CHECK (capacity > 0)`; por defecto `WAITING_ROOM_DEFAULT_CAPACITY` (1 000) |
| `access_ttl_seconds` | integer | NOT NULL, `CHECK (access_ttl_seconds > 0)`; por defecto `WAITING_ROOM_ACCESS_TTL_SECONDS` (120) |
| `admitted_watermark` | bigint | NOT NULL DEFAULT 0, `CHECK (admitted_watermark >= 0)`; mayor `queue_number` admitido |
| `updated_at` | timestamptz | NOT NULL DEFAULT now() |

- La fila se bloquea (`FOR UPDATE`) en cada ciclo de admisión para serializar las admisiones del
  partido (research R4). Nadie más la bloquea; el estado del turno solo la lee.
- La capacidad y la vigencia se cambian con datos, con un `UPDATE` por partido, sin tocar código
  (Principio IX). Las variables de entorno solo dan los valores por defecto de una sala nueva.

### `turns`: turno en la sala

| Columna | Tipo | Reglas |
|---|---|---|
| `id` | uuid PK | |
| `match_id` | uuid FK → waiting_rooms | NOT NULL |
| `user_id` | text | NOT NULL; `sub` del JWT (identificador opaco) |
| `queue_number` | bigint | NOT NULL, `UNIQUE`; `DEFAULT nextval('turn_queue_number_seq')` (R3) |
| `state` | text | NOT NULL, `CHECK (state IN ('WAITING','ADMITTED','ENDED'))` |
| `joined_at` | timestamptz | NOT NULL DEFAULT now() |
| `admitted_at` | timestamptz | Presente desde la admisión |
| `access_expires_at` | timestamptz | Presente desde la admisión; `CHECK (access_expires_at > admitted_at)` |
| `reservation_id` | uuid FK → reservations | NULL hasta apartar; `UNIQUE` |
| `ended_at` | timestamptz | Presente si está `ENDED` |
| `ended_reason` | text | `CHECK (ended_reason IN ('ACCESS_EXPIRED','PURCHASED','RESERVATION_EXPIRED'))`; presente si está `ENDED` |

- `CHECK` de coherencia por estado: `WAITING` ⇒ sin `admitted_at`; `ADMITTED` ⇒ `admitted_at` y
  `access_expires_at` presentes; `ENDED` ⇒ `ended_at` y `ended_reason` presentes.
- **Índice `UNIQUE` parcial `(match_id, user_id) WHERE state IN ('WAITING','ADMITTED')`**: impide un
  segundo turno vigente para el mismo aficionado (FR-032, Principio IX). También sirve para buscar
  el turno vigente al ingresar y al apartar.
- Índice parcial `(match_id, queue_number) WHERE state = 'WAITING'`: la admisión toma los primeros
  en espera por orden de llegada, y el listado del administrador pagina por número.
- Índice parcial `(match_id) WHERE state = 'ADMITTED'`: la admisión termina y cuenta los admitidos.
- **Posición** (estado `WAITING`) = `max(1, queue_number − waiting_rooms.admitted_watermark)`.
- **Estado expuesto** (proyección con `now()`): `ADMITTED` se muestra como `ENDED` con el motivo que
  corresponda si el acceso venció sin reserva, o si la reserva ya está confirmada o vencida (FR-033,
  R7).

### `reservations`: reserva

| Columna | Tipo | Reglas |
|---|---|---|
| `id` | uuid PK | |
| `match_id` | uuid FK → matches | NOT NULL |
| `user_id` | text | NOT NULL |
| `status` | text | NOT NULL, `CHECK (status IN ('ACTIVE','CONFIRMED','EXPIRED','CANCELLED'))` |
| `created_at` | timestamptz | NOT NULL DEFAULT now() |
| `expires_at` | timestamptz | NOT NULL; `now() + interval '300 seconds'` en el mismo `INSERT`; `CHECK (expires_at > created_at)` |
| `confirmed_at` | timestamptz | Presente si está `CONFIRMED` |
| `expired_at` | timestamptz | Presente si se persistió `EXPIRED` |

- **Índice `UNIQUE` parcial `(user_id, match_id) WHERE status = 'ACTIVE'`**: una reserva activa por
  aficionado y partido (FR-006). Antes de insertar, el servicio vence en forma diferida la reserva
  activa ya vencida del mismo aficionado.
- Índice parcial `(expires_at) WHERE status = 'ACTIVE'`: el ticker persiste los vencimientos.
- Índices `(match_id, created_at DESC, id)` y `(user_id, created_at DESC, id)`: listados paginados
  por cursor para el administrador (FR-021) y para el aficionado.
- La duración de 300 s es una constante única en `services/reservations.py` (Principio II).
- `CANCELLED` existe por el Principio II, pero no tiene transición en este alcance (spec).
- **Estado expuesto**: `ACTIVE` con `expires_at <= now()` se muestra como `EXPIRED` (FR-019).

### `reservation_seats`: asientos de una reserva

| Columna | Tipo | Reglas |
|---|---|---|
| `reservation_id` | uuid FK → reservations | PK compuesta |
| `seat_id` | bigint FK → seats | PK compuesta |
| `price` | numeric(12,2) | NOT NULL, `CHECK (price >= 0)`; precio de la zona al apartar |

Guarda qué asientos tuvo cada reserva, aunque luego se liberen, para mostrar la reserva y calcular
el monto. El servicio limita a 1 a 4 filas por reserva, y el esquema de entrada también lo valida
(FR-006).

### `purchases`: compra

| Columna | Tipo | Reglas |
|---|---|---|
| `id` | uuid PK | |
| `reservation_id` | uuid FK → reservations | NOT NULL |
| `user_id` | text | NOT NULL |
| `amount` | numeric(12,2) | NOT NULL, `CHECK (amount >= 0)`; suma de `reservation_seats.price` |
| `payment_token` | text | NOT NULL; dato de pago simulado. **Nunca se devuelve ni se registra en logs** (CHK032). |
| `status` | text | NOT NULL, `CHECK (status IN ('PENDING','CONFIRMED','REJECTED','EXPIRED'))` |
| `status_reason` | text | Motivo legible de un resultado negativo |
| `payment_attempted` | boolean | NOT NULL DEFAULT false; true en cuanto se llama a la pasarela |
| `payment_reference` | text | Referencia del cobro aprobado |
| `refund_status` | text | NOT NULL DEFAULT `'NOT_REQUIRED'`, `CHECK (refund_status IN ('NOT_REQUIRED','PENDING','REFUNDED'))` |
| `created_at` | timestamptz | NOT NULL DEFAULT now() |
| `finalized_at` | timestamptz | Presente en un estado final |

- **Índice `UNIQUE` parcial `(reservation_id) WHERE status <> 'REJECTED'`**: como máximo una compra
  no rechazada por reserva, aunque se confirme desde dos pestañas (FR-011, R11).
- Índice `(user_id, created_at DESC, id)`: listado del aficionado. El listado del administrador por
  partido usa el índice de `reservations` y une por `reservation_id` (índice `(reservation_id)`).
- Índice parcial `(created_at) WHERE status = 'PENDING'`: el ticker vence las compras pendientes
  cuya reserva venció (FR-017).
- **Estado expuesto**: `PENDING` con la reserva vencida se muestra como `EXPIRED` (FR-017).

### `tickets`: entrada

| Columna | Tipo | Reglas |
|---|---|---|
| `id` | uuid PK | |
| `match_id` | uuid FK → matches | NOT NULL |
| `seat_id` | bigint FK → seats | NOT NULL |
| `user_id` | text | NOT NULL |
| `purchase_id` | uuid FK → purchases | NOT NULL |
| `created_at` | timestamptz | NOT NULL DEFAULT now() |

- **`UNIQUE (match_id, seat_id)`**: la garantía de cero sobreventa en la base, aunque falle
  cualquier otra capa (Principio I, FR-007).
- Índice `(user_id, match_id)`: cuenta las entradas para el tope de 4 por aficionado y partido, al
  apartar (FR-006) y al ingresar a la sala (FR-032).

### `idempotency_keys`: claves de idempotencia (Principio III)

| Columna | Tipo | Reglas |
|---|---|---|
| `user_id` | text | PK compuesta: la clave solo vale para su dueño (CHK010) |
| `key` | text | PK compuesta; `CHECK (length(key) BETWEEN 8 AND 128)` |
| `operation` | text | NOT NULL; ruta de la operación, por ejemplo `POST /v1/matches/{matchId}/reservations` |
| `request_fingerprint` | text | NOT NULL; SHA-256 de la ruta y del cuerpo normalizado |
| `response_status` | smallint | NOT NULL |
| `response_location` | text | |
| `response_body` | jsonb | NOT NULL; el recibo inmutable (R10) |
| `created_at` | timestamptz | NOT NULL DEFAULT now() |
| `expires_at` | timestamptz | NOT NULL DEFAULT now() + interval '24 hours' (CHK011) |

- Se inserta al inicio de la transacción de negocio.
- **Segunda petición concurrente con la misma clave**: espera en el índice de la PK hasta que la
  primera termine, con `lock_timeout` como tope. Si el tope se agota, responde 409
  `idempotency-key-in-progress` (CHK012). Si la primera:
  - hizo commit y el cuerpo coincide: se devuelve el recibo guardado;
  - hizo commit y el cuerpo difiere: 422 `idempotency-key-mismatch`;
  - se revirtió: la segunda continúa como una petición nueva.
- Solo se guardan los éxitos; un rechazo de negocio revierte todo, incluida la clave (CHK013).
- Índice `(expires_at)`: el ticker borra las claves vencidas.

### `outbox`: eventos por publicar (Principio III)

| Columna | Tipo | Reglas |
|---|---|---|
| `id` | bigint identidad PK | Orden de publicación |
| `event_id` | uuid | NOT NULL, `UNIQUE`; viaja en el mensaje para trazabilidad |
| `event_type` | text | NOT NULL, `CHECK (event_type IN ('purchase.requested','refund.requested'))` |
| `aggregate_id` | uuid | NOT NULL; `purchase_id` |
| `payload` | jsonb | NOT NULL; sin datos de pago ([contracts/queue-events.md](./contracts/queue-events.md)) |
| `correlation_id` | text | NOT NULL; se propaga como atributo del mensaje SQS (Principio VI) |
| `created_at` | timestamptz | NOT NULL DEFAULT now() |
| `claimed_until` | timestamptz | Reclamo temporal del relé (R13) |
| `sent_at` | timestamptz | Presente cuando se publicó |

Índice parcial `(id) WHERE sent_at IS NULL`: el relé reclama los pendientes en orden y mide el
atraso (`OutboxOldestAgeSeconds`).

### Secuencia

`turn_queue_number_seq`: `bigint`, global, sin ciclo. Da el orden de llegada a la sala (R3).

## Máquinas de estados

### Turno

```mermaid
stateDiagram-v2
    [*] --> WAITING: ingresar (POST turns)
    WAITING --> ADMITTED: ciclo de admisión (lugar libre, orden de llegada)
    ADMITTED --> ENDED: acceso vencido sin reserva (ACCESS_EXPIRED)
    ADMITTED --> ENDED: compra confirmada (PURCHASED)
    ADMITTED --> ENDED: reserva vencida (RESERVATION_EXPIRED)
    ENDED --> [*]
```

Un pago rechazado no termina el turno mientras la reserva siga activa (FR-035). Con el estado
`ENDED`, el aficionado puede volver a ingresar, con una clave de idempotencia nueva, y recibe un
turno nuevo al final de la fila.

### Reserva

```mermaid
stateDiagram-v2
    [*] --> ACTIVE: apartar (expires_at = now() + 300 s)
    ACTIVE --> CONFIRMED: pago aprobado y expires_at > now()
    ACTIVE --> EXPIRED: expires_at <= now() sin confirmación
    ACTIVE --> CANCELLED: decisión del dueño (fuera de alcance)
    CONFIRMED --> [*]
    EXPIRED --> [*]
    CANCELLED --> [*]
```

### Compra

```mermaid
stateDiagram-v2
    [*] --> PENDING: confirmar (202)
    PENDING --> CONFIRMED: aprobado y reserva vigente
    PENDING --> REJECTED: la pasarela rechaza (la reserva sigue ACTIVE)
    PENDING --> EXPIRED: aprobado tras el vencimiento, o la reserva vence sin resultado
    CONFIRMED --> [*]
    REJECTED --> [*]
    EXPIRED --> [*]
```

### Reembolso (`purchases.refund_status`)

```mermaid
stateDiagram-v2
    [*] --> NOT_REQUIRED
    NOT_REQUIRED --> PENDING: compra EXPIRED con cobro aprobado o incierto
    PENDING --> REFUNDED: la pasarela confirma la reversión
    REFUNDED --> [*]
```

### Asiento

```mermaid
stateDiagram-v2
    [*] --> AVAILABLE
    AVAILABLE --> HELD: apartar
    HELD --> SOLD: compra confirmada
    HELD --> AVAILABLE: vencimiento (por tiempo de inmediato; el ticker lo persiste)
    SOLD --> [*]
```

## Orden de bloqueo

Todas las transacciones bloquean en este orden, para evitar interbloqueos:

**`waiting_rooms` → `turns` → `reservations` → `purchases` → `seats` (por `id` ascendente) →
`tickets`**

| Operación | Bloquea |
|---|---|
| Ingresar a la sala | Nada existente; inserta en `turns` e `idempotency_keys`. Si termina en forma diferida el turno vencido del propio aficionado, bloquea solo esa fila. |
| Ciclo de admisión | `waiting_rooms` (la fila del partido, con `FOR NO KEY UPDATE` para no chocar con el `FOR KEY SHARE` de la FK de cada ingreso) → `turns` admitidos y los primeros en espera. Lee `reservations` sin bloquear. |
| Apartar | Turno propio → reserva activa vencida propia (vencimiento diferido) → asientos pedidos, con `FOR UPDATE NOWAIT` en orden de `id`. |
| Confirmar compra (`POST`) | Reserva (`FOR UPDATE`) → inserta en `purchases` y `outbox`. |
| Aplicar el resultado del pago | `reservations` → `purchases` → `seats` → inserta en `tickets`. |
| Persistir vencimientos (ticker) | `reservations` (`SKIP LOCKED`, en lotes) → `seats`. |

## Invariantes y dónde se garantizan

| Invariante | Garantía | Requisitos |
|---|---|---|
| Un asiento se vende una sola vez | `tickets UNIQUE (match_id, seat_id)` + bloqueo de asientos | FR-007, SC-001, Principio I |
| Una reserva activa por aficionado y partido | Índice parcial en `reservations` | FR-006 |
| Como máximo 4 asientos por aficionado y partido | Cuenta de `tickets` + asientos pedidos en la transacción de apartar, que es única por el índice anterior | FR-006 |
| Como máximo una compra no rechazada por reserva | Índice parcial en `purchases` | FR-011, SC-002 |
| Un turno vigente por aficionado y partido | Índice parcial en `turns` | FR-032, Principio IX |
| Admitidos ≤ capacidad | Admisión serializada por el bloqueo de `waiting_rooms`; solo la admisión aumenta la ocupación | FR-031, SC-013 |
| Admisión por orden de llegada | `ORDER BY queue_number` en la admisión, sin `SKIP LOCKED` | FR-032, SC-014 |
| La reserva dura 300 s exactos | `expires_at` en el mismo `INSERT` + `CHECK` | FR-003, Principio II |
| La sala no modifica la reserva | `reservations` no referencia a `turns`; ninguna operación de la sala escribe en `reservations` | Principio IX |
| Sin decisiones con el reloj de la aplicación | `now()` en el SQL | Principio I |
