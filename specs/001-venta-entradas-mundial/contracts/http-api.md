# Contrato de la API HTTP (v1)

**Funcionalidad**: [../spec.md](../spec.md) | **Plan**: [../plan.md](../plan.md) | **Modelo**:
[../data-model.md](../data-model.md)

Este contrato se define antes de implementar (Principio IV). La fuente versionada será
`contracts/openapi.json`, generado desde la aplicación FastAPI; una prueba fallará si difiere de lo
que se describe aquí.

## Convenciones

| Tema | Regla |
|---|---|
| Base | Todas las rutas bajo `/v1`. Recursos en plural, anidados cuando hay pertenencia. |
| Autenticación | `Authorization: Bearer <JWT>` en todo salvo `GET /v1/health`. RS256, con `exp`, `iss` y `aud` validados. |
| Roles | `fan` y `admin`, tomados de `cognito:groups`. Un usuario con los dos grupos se trata como `admin`. |
| Idempotencia | `Idempotency-Key` es obligatoria en todo `POST`: de 8 a 128 caracteres (se recomienda un UUID), por usuario, durante 24 h. Si falta o está mal formada: 422. |
| Correlación | `X-Correlation-ID` es opcional en la petición; se genera si falta y siempre se devuelve en la respuesta. |
| Tiempo | Todas las fechas en RFC 3339, en UTC. Las respuestas de estado incluyen `server_time`. |
| Recibos | Los `POST` devuelven un recibo inmutable; el estado vivo se consulta con `GET` sobre `Location` (research R10). |
| Entrada | Pydantic con `extra="forbid"`: un campo desconocido produce 422. |
| Paginación | `?cursor=<opaco>&limit=<1..100, por defecto 20>`. La respuesta trae `{ "items": [...], "next_cursor": string \| null }`. |
| Errores | `application/problem+json` (RFC 9457) con `type`, `title`, `status`, `detail`, `instance` y `correlation_id`, más los campos de extensión de cada tipo. |
| Throttling | El exceso responde 429 Problem Details con `Retry-After`. Los límites por ruta están en [research R21](../research.md#r21-análisis-de-capacidad-principio-ix). |

## Resumen de endpoints

| Método y ruta | Rol | Éxito | Errores propios |
|---|---|---|---|
| `GET /v1/health` | Público | 200 | 503 |
| `POST /v1/matches/{matchId}/turns` | fan | 201 (nuevo) o 200 (vigente) | 403, 404, 409 `ticket-limit-reached`, 422 |
| `GET /v1/matches/{matchId}/turns/{turnId}` | fan (dueño) | 200 | 403, 404 |
| `GET /v1/matches/{matchId}/turns` | admin | 200 | 403, 404, 422 |
| `POST /v1/matches/{matchId}/reservations` | fan | 201 | 403 `waiting-room-access-required`, 404, 409 `seat-unavailable`, `active-reservation-exists`, `ticket-limit-exceeded`, 422 |
| `GET /v1/reservations/{reservationId}` | fan (dueño) o admin | 200 | 403, 404 |
| `GET /v1/reservations` | fan (solo las suyas) o admin | 200 | 422 |
| `POST /v1/reservations/{reservationId}/purchases` | fan (dueño) | 202 | 403, 404, 409 `reservation-expired`, `reservation-not-active`, `purchase-already-exists`, 422 |
| `GET /v1/purchases/{purchaseId}` | fan (dueño) o admin | 200 | 403, 404 |
| `GET /v1/purchases` | fan (solo las suyas) o admin | 200 | 422 |

Todos los endpoints autenticados pueden responder además 401, 429, 500 y 503.

## Sala de espera

### `POST /v1/matches/{matchId}/turns`: ingresar a la sala

Crea un turno o devuelve el vigente (FR-030 a FR-033).

- **Encabezados**: `Idempotency-Key` (obligatorio).
- **Cuerpo**: vacío (`{}`).
- **201 Created** (turno nuevo) o **200 OK** (ya tenía un turno vigente). Encabezados: `Location:
  /v1/matches/{matchId}/turns/{turnId}` y `Retry-After: <segundos>` (cuándo consultar por primera
  vez).

| Campo del recibo | Tipo | Descripción |
|---|---|---|
| `turn_id` | uuid | Identificador del turno |
| `match_id` | uuid | Partido |
| `queue_number` | integer | Número de llegada |
| `joined_at` | date-time | Momento de ingreso |

- **Errores**:
  - 403 `forbidden`: rol `admin`; el administrador no ingresa a la sala (FR-037).
  - 404 `not-found`: el partido o su sala no existen.
  - 409 `ticket-limit-reached`: ya tiene 4 entradas del partido (FR-032). Extensiones: `limit`, `current`.

### `GET /v1/matches/{matchId}/turns/{turnId}`: estado del turno

Solo para el dueño (CHK029).

- **200 OK**. El encabezado `Retry-After` solo va cuando el estado es `WAITING`: 3 s hasta la
  posición 1 000, 15 s hasta la 10 000 y 60 s más allá.

| Campo | Tipo | Descripción |
|---|---|---|
| `turn_id`, `match_id`, `queue_number`, `joined_at` | | Como en el recibo |
| `state` | `WAITING` \| `ADMITTED` \| `ENDED` | Proyectado con la hora de la base: un acceso vencido nunca aparece como `ADMITTED` |
| `position` | integer \| null | Solo en `WAITING`: `max(1, queue_number − marca de admisión)`. Nunca aumenta. |
| `access_expires_at` | date-time \| null | En `ADMITTED`: hasta cuándo puede apartar |
| `reservation_url` | string \| null | En `ADMITTED` o `ENDED`, si apartó |
| `ended_reason` | `ACCESS_EXPIRED` \| `PURCHASED` \| `RESERVATION_EXPIRED` \| null | En `ENDED` |
| `retry_after_seconds` | integer \| null | El mismo valor que el encabezado |
| `server_time` | date-time | Hora de la base |

- **Errores**: 403 `forbidden` (turno de otro aficionado); 404 `not-found`.

### `GET /v1/matches/{matchId}/turns`: listado y resumen (administrador)

FR-037 y "consulta todo".

- **Consulta**: `state` (opcional: `WAITING`, `ADMITTED` o `ENDED`), `cursor` y `limit`. El orden
  es por `queue_number`.
- **200 OK**:

| Campo | Tipo | Descripción |
|---|---|---|
| `summary.capacity` | integer | Capacidad configurada |
| `summary.waiting_count` | integer | Turnos en espera |
| `summary.admitted_count` | integer | Accesos vigentes (proyectados con la hora de la base) |
| `summary.admitted_watermark` | integer | Mayor número admitido |
| `items[]` | Turno | Los campos de estado más `user_id` |
| `next_cursor` | string \| null | |

- **Errores**: 403 `forbidden` (rol `fan`); 404 `not-found`; 422 `validation-error` (filtro
  inválido).

## Reservas

### `POST /v1/matches/{matchId}/reservations`: apartar

FR-001 a FR-008, FR-030 y FR-034.

- **Encabezados**: `Idempotency-Key` (obligatorio).
- **Cuerpo**:

| Campo | Tipo | Reglas |
|---|---|---|
| `seats` | array | De 1 a 4 elementos, sin repetidos (FR-006) |
| `seats[].zone` | string | Nombre de la zona |
| `seats[].row` | string | Fila |
| `seats[].number` | integer | Mayor que 0 |

- **201 Created**. Encabezado: `Location: /v1/reservations/{reservationId}`.

| Campo del recibo | Tipo | Descripción |
|---|---|---|
| `reservation_id` | uuid | |
| `match_id` | uuid | |
| `seats[]` | `{zone, row, number, price}` | Asientos apartados |
| `amount` | string decimal | Suma de los precios |
| `created_at` | date-time | |
| `expires_at` | date-time | Exactamente `created_at` + 300 s (FR-003) |

- **Errores**:
  - 403 `forbidden`: rol `admin` (FR-022).
  - 403 `waiting-room-access-required`: sin acceso vigente desde la sala (en espera, sin turno,
    turno terminado o acceso vencido), aunque el aficionado tenga una reserva activa.
    Extensiones: `turn_state`, `position`, `turn_url` y, si tiene una reserva activa,
    `reservation_url` (FR-030, FR-034, R5).
  - 404 `not-found`: partido inexistente, o un asiento que no existe o no pertenece al partido.
    Extensiones: `unknown_seats[]`.
  - 409 `seat-unavailable`: algún asiento está apartado, vendido o en disputa; no se aparta
    ninguno (FR-002). Extensiones: `unavailable_seats[]`.
  - 409 `active-reservation-exists`: ya tiene una reserva activa en el partido. Extensiones:
    `reservation_url`.
  - 409 `ticket-limit-exceeded`: entradas compradas más asientos pedidos superan 4. Extensiones:
    `limit`, `current`.
  - 409 `idempotency-key-in-progress`; 422 `idempotency-key-mismatch`; 422 `validation-error`
    (más de 4 asientos, repetidos o campos desconocidos).

### `GET /v1/reservations/{reservationId}`: estado de la reserva

Para el dueño o el administrador.

- **200 OK**:

| Campo | Tipo | Descripción |
|---|---|---|
| `reservation_id`, `match_id`, `user_id` | | `user_id` solo para el administrador |
| `status` | `ACTIVE` \| `CONFIRMED` \| `EXPIRED` \| `CANCELLED` | Proyectado: nunca `ACTIVE` si venció (FR-019) |
| `seats[]`, `amount`, `created_at`, `expires_at` | | |
| `purchases[]` | `{purchase_id, status, url}` | Compras de la reserva, incluidas las rechazadas |
| `server_time` | date-time | Para la cuenta regresiva (FR-004, SC-005) |

- **Errores**: 403 `forbidden` (reserva ajena); 404 `not-found`.

### `GET /v1/reservations`: listado

- **Consulta**: `match_id`, `status`, `user_id` (solo el administrador), `cursor` y `limit`. Para
  el rol `fan`, `user_id` se fija en el `sub` y no se puede elegir.
- **200 OK**: `{items: [Reserva], next_cursor}`. El orden es `created_at DESC, id DESC`.

## Compras

### `POST /v1/reservations/{reservationId}/purchases`: confirmar la compra

FR-009 a FR-015.

- **Encabezados**: `Idempotency-Key` (obligatorio).
- **Cuerpo**: `payment_token` (string, de 3 a 64 caracteres): token del medio de pago simulado
  (research R24). Nunca se devuelve ni se registra en logs.
- **202 Accepted**. Encabezado: `Location: /v1/purchases/{purchaseId}`.

| Campo del recibo | Tipo | Descripción |
|---|---|---|
| `purchase_id` | uuid | |
| `reservation_id` | uuid | |
| `amount` | string decimal | |
| `created_at` | date-time | |

- **Errores**:
  - 403 `forbidden`: reserva ajena o rol `admin` (FR-014, FR-022).
  - 404 `not-found`: la reserva no existe.
  - 409 `reservation-expired`: la reserva venció (FR-014). Extensiones: `expires_at`.
  - 409 `reservation-not-active`: la reserva ya está confirmada. Extensiones: `reservation_url`.
  - 409 `purchase-already-exists`: ya hay una compra no rechazada para esta reserva, por ejemplo
    desde otra pestaña. Extensiones: `purchase_url` (R11).
  - 409 `idempotency-key-in-progress`; 422 `idempotency-key-mismatch`; 422 `validation-error`.

### `GET /v1/purchases/{purchaseId}`: estado de la compra

Para el dueño o el administrador (FR-018).

- **200 OK**:

| Campo | Tipo | Descripción |
|---|---|---|
| `purchase_id`, `reservation_id`, `match_id`, `user_id` | | `user_id` solo para el administrador |
| `status` | `PENDING` \| `CONFIRMED` \| `REJECTED` \| `EXPIRED` | Proyectado: una compra `PENDING` con la reserva vencida se muestra `EXPIRED` (FR-017) |
| `status_reason` | string \| null | Motivo de un resultado negativo |
| `refund_status` | `NOT_REQUIRED` \| `PENDING` \| `REFUNDED` | Reversión del cobro (FR-013, CHK020) |
| `seats[]`, `amount` | | |
| `reservation_expires_at` | date-time | |
| `created_at`, `finalized_at` | date-time | |
| `server_time` | date-time | |

`payment_token` no aparece en ninguna respuesta.

- **Errores**: 403 `forbidden` (compra ajena); 404 `not-found`.

### `GET /v1/purchases`: listado

- **Consulta**: `match_id`, `status`, `user_id` (solo el administrador), `cursor` y `limit`. Para
  el rol `fan` se fija su `sub` (FR-020, FR-021).
- **200 OK**: `{items: [Compra], next_cursor}`. El orden es `created_at DESC, id DESC`.

## Salud

### `GET /v1/health`

Sin autenticación (Principio V). Comprueba la conexión a PostgreSQL. Responde **200** con
`{"status": "ok"}` o **503** Problem Details sin detalles internos.

## Catálogo de errores (Problem Details)

El `type` es una URI relativa, `/problems/<código>`.

| `type` | Estado | Cuándo | Siguiente paso indicado (FR-029) |
|---|---|---|---|
| `unauthorized` | 401 | Sin token, o token inválido o vencido. Incluye `WWW-Authenticate: Bearer`. | Iniciar sesión otra vez |
| `forbidden` | 403 | Rol incorrecto o recurso ajeno. No revela datos del recurso. | Ninguno |
| `waiting-room-access-required` | 403 | Apartar sin acceso vigente desde la sala | Ingresar a la sala o esperar el turno |
| `not-found` | 404 | Recurso inexistente | Revisar el identificador |
| `seat-unavailable` | 409 | Asiento apartado, vendido o en disputa | Elegir otros asientos |
| `active-reservation-exists` | 409 | Ya hay una reserva activa en el partido | Completar o esperar la reserva actual |
| `ticket-limit-exceeded` / `ticket-limit-reached` | 409 | Se superaría el tope de 4 | Ninguno |
| `reservation-expired` | 409 | Compra sobre una reserva vencida | Volver a la sala y apartar de nuevo |
| `reservation-not-active` | 409 | Compra sobre una reserva confirmada | Consultar la compra existente |
| `purchase-already-exists` | 409 | Segunda compra no rechazada | Consultar `purchase_url` |
| `idempotency-key-in-progress` | 409 | Misma clave aún en proceso | Reintentar en unos segundos |
| `idempotency-key-mismatch` | 422 | Misma clave con otro cuerpo | Usar una clave nueva |
| `validation-error` | 422 | Entrada inválida. Extensiones: `errors[]` con `loc` y `msg`. | Corregir la petición |
| `rate-limited` | 429 | Throttling de API Gateway o WAF. Incluye `Retry-After`. | Reintentar después de `Retry-After` |
| `internal-error` | 500 | Error inesperado. Mensaje genérico y `correlation_id`, sin trazas. | Reintentar o reportar el `correlation_id` |
| `service-unavailable` | 503 | Base no disponible o dependencia agotada. Incluye `Retry-After`. | Reintentar después de `Retry-After` |
