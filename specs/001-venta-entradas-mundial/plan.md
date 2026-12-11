# Plan de implementación: Venta de entradas para un partido del Mundial

**Rama**: `001-ticket-holds-purchase` (carpeta de la funcionalidad: `001-venta-entradas-mundial`) |
**Fecha**: 2026-12-11 | **Spec**: [spec.md](./spec.md) | **Constitución**: v1.1.0

**Artefactos de esta fase**: [research.md](./research.md) · [data-model.md](./data-model.md) ·
[contracts/http-api.md](./contracts/http-api.md) · [contracts/queue-events.md](./contracts/queue-events.md)
· [quickstart.md](./quickstart.md)

## Resumen

Backend para vender 40 000 asientos a 200 000 aficionados que llegan en los primeros 10 minutos.
El aficionado:

1. Ingresa a una **sala de espera virtual** que deja como máximo 1 000 accesos simultáneos
   (configurable).
2. Ya admitido, **aparta de 1 a 4 asientos** por zona, fila y número durante 5 minutos.
3. **Confirma la compra**, que se cobra de forma asíncrona por SQS.
4. **Consulta el estado** cuando quiera.
5. Si no paga, la reserva **vence sola**.

Enfoque técnico:

- **PostgreSQL es el único punto de coordinación.** Garantiza:
  - la cero sobreventa, con `UNIQUE` en las entradas y `FOR UPDATE NOWAIT` en los asientos;
  - la capacidad de la sala, con un ciclo de admisión serializado por un bloqueo de fila;
  - el turno único y la compra única, con índices `UNIQUE` parciales;
  - la idempotencia, con claves por usuario guardadas en la misma transacción.
- **El tiempo decide en la base**: todo vencimiento se evalúa con `now()` en cada lectura y
  escritura. Una Lambda de mantenimiento (*ticker*) solo persiste los estados y admite a los
  siguientes, así que su atraso no rompe ninguna regla.
- **Presión de entrada en capas**: WAF por usuario, throttling por ruta en API Gateway, la sala,
  `Retry-After` adaptativo, concurrencia de Lambda acotada, RDS Proxy y `MaximumConcurrency` en la
  cola de pagos.
- **Sin Redis**: el análisis de capacidad (research R21) estima un pico de unas 7 500 operaciones
  simples por segundo y 1,6 vCPU de base de datos. PostgreSQL alcanza.

## Contexto técnico

**Lenguaje y versión**: Python 3.12

**Dependencias principales**: FastAPI, Pydantic v2 y pydantic-settings; Mangum; psycopg 3 con
psycopg_pool; PyJWT con cryptography; boto3 (SQS); AWS Lambda Powertools (Logger, Metrics y
Tracer). Gestión con uv, en `backend/pyproject.toml`, con tres grupos: `server` (uvicorn), `dev`
(pytest, httpx, ruff, mypy, pip-audit y cfn-lint) y `load` (locust). Migraciones con dbmate
(contenedor, sin dependencia de Python).

**Almacenamiento**: PostgreSQL 16 en local y PostgreSQL 15+ en AWS (RDS o Aurora detrás de RDS
Proxy); montos en `NUMERIC`. Mensajería: SQS estándar `payments` con su DLQ; ElasticMQ en local.

**Pruebas**: pytest contra el PostgreSQL real de `docker compose`, con concurrencia por hilos y
conexiones separadas, prueba del contrato OpenAPI y Locust a escala reducida (research R19 y R20).

**Plataforma objetivo**: AWS Lambda (python3.12, arm64) detrás de API Gateway REST API, con AWS SAM.
En local, todo con `docker compose up`.

**Tipo de proyecto**: servicio web (API REST) con procesos en segundo plano, más un frontend
Angular mínimo y opcional en `frontend/`. Toda la funcionalidad se puede usar por la API sin el
frontend (Restricciones técnicas).

**Objetivos de rendimiento** (spec):

| Objetivo | Meta | Criterio |
|---|---|---|
| Apartar | p95 < 2 s | SC-006 |
| Ritmo de confirmación | ≥ 67 asientos/s | SC-007 |
| Compra hasta su estado final | 95 % en < 30 s | SC-008 |
| Rechazo del exceso | < 1 s | SC-009 |
| Admisión de un lugar liberado | < 5 s | SC-015 |
| Consulta de posición | p95 < 1 s con 199 000 esperando | SC-016 |

**Restricciones**:

- Reserva de 300 s exactos y acceso de 120 s, evaluados con `now()`.
- Ninguna llamada de red con una transacción abierta.
- `statement_timeout` de 2 s en la API y `lock_timeout` de 500 ms.
- Paquete de Lambda chico, para el arranque en frío.
- Plazo del caso: 1 día. Las historias se implementan en orden de prioridad.

**Escala**: 200 000 en espera, 1 000 admitidos, 40 000 asientos y ráfagas de 3 000 ingresos por
segundo. Unas 7 450 peticiones por segundo en el pico (research R21).

Todas las incógnitas quedaron resueltas en [research.md](./research.md); no queda ningún NEEDS
CLARIFICATION.

## Constitution Check (antes de la investigación)

*Puerta: debe pasar antes de la Fase 0. Se revisa otra vez después de la Fase 1.*

| Principio | Cómo lo cumple el enfoque | Estado |
|---|---|---|
| I. Cero sobreventa y consistencia (no negociable) | `tickets UNIQUE (match_id, seat_id)`; `FOR UPDATE NOWAIT` en orden de `seats.id`; una transacción por operación (incluidas la clave de idempotencia y el outbox); sin red dentro de las transacciones; `now()` en el SQL; `CHECK`, `FK` y `UNIQUE` declarados | ✅ |
| II. Reserva temporal de 300 s | `expires_at = now() + 300 s` en el mismo `INSERT`, como constante única; estados con `CANCELLED`, sin la transición `ACTIVE → CANCELLED` porque la spec deja la cancelación fuera de alcance (desviación registrada en Complexity Tracking); disponibilidad y estado proyectados con `now()`; nunca se devuelve `ACTIVE` vencida; `expires_at` y `server_time` en las respuestas | ✅ con desviación registrada |
| III. Idempotencia y resiliencia | `Idempotency-Key` en todo `POST`, guardada por `(user_id, key)` con huella y respuesta durante 24 h; consumidor idempotente por transiciones condicionales; `ReportBatchItemFailures`; reintentos de 1, 2 y 4 s ante fallas transitorias de la pasarela (consumidor) y de SQS (relé del outbox); ante una falla de PostgreSQL, la API responde 503 con `Retry-After` sin reintentar dentro de la petición, para no multiplicar la carga en el pico; outbox; DLQ con `maxReceiveCount` 3 y `VisibilityTimeout` de 6 veces el timeout | ✅ |
| IV. Contrato primero | Contrato en [contracts/](./contracts/) antes de implementar; `/v1` con sustantivos en plural; 201 y 202 con `Location`; 404, 409 y 422; paginación por cursor; `openapi.json` generado y verificado por una prueba | ✅ |
| V. Seguridad | JWT RS256 con `exp`, `iss` y `aud`; roles `fan` y `admin`; dueño por `sub`; 401 frente a 403 (incluido "sin acceso de la sala"); Problem Details sin trazas; Pydantic con `extra="forbid"`; SQL parametrizado con S608; secretos en variables de entorno o Secrets Manager; CORS con lista explícita; throttling; `pip-audit` | ✅ |
| VI. Observabilidad | Powertools Logger, Metrics y Tracer; `correlation_id` de punta a punta a través del outbox y SQS; métricas de negocio, de la cola y de la sala; alarmas de DLQ y de admisión detenida; `GET /v1/health` | ✅ |
| VII. Capas, tipado y simplicidad | `routers → services → repositories`; handlers delgados; `mypy --strict` y `ruff`; sin ORM ni interfaces de una sola implementación; un solo almacén | ✅ |
| VIII. Pruebas de invariantes | PostgreSQL real; concurrencia, idempotencia, sala y vencimiento manipulando la base; mocks solo para la pasarela | ✅ |
| IX. Sala de espera | Sala en PostgreSQL; capacidad configurable por partido; admisión serializada; orden por `queue_number`; `UNIQUE` parcial más la clave; acceso con `access_expires_at = now() + ttl`; validación en `services/` dentro de la transacción de apartar con 403; la sala no escribe en `reservations`; `Retry-After`; análisis de capacidad | ✅ |
| Restricciones técnicas | Stack obligatorio; RDS Proxy; SAM con las Lambdas (incluida la admisión), API, colas, DLQ, throttling y trazas; un solo comando en local; frontend opcional (Angular) que no hace falta para usar la API | ✅ (WAF, en Complexity Tracking) |
| Flujo de trabajo | Spec Kit en orden; commits por fase (los hace el autor); puerta de calidad; evidencia en `/ai`; el README incluye el análisis de capacidad | ✅ |

**Resultado**: pasa. La única pieza fuera de las Restricciones técnicas (AWS WAF) y la única
desviación de un principio (la cancelación de reservas del Principio II, fuera de alcance) están
justificadas en Complexity Tracking.

## Arquitectura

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

### Componentes y responsabilidades

| Componente | Responsabilidad |
|---|---|
| AWS WAF | Límite por usuario (encabezado `Authorization`) y por IP (FR-027) |
| API Gateway REST | Throttling por etapa y por ruta, 429 como Problem Details con `Retry-After`, CORS, X-Ray |
| **Lambda API** | Todos los endpoints de [contracts/http-api.md](./contracts/http-api.md): validación JWT, roles y dueño, idempotencia, transacciones de ingreso, apartado y confirmación, y lecturas proyectadas |
| **Lambda ticker** | Cada segundo: **ciclo de admisión de la sala**, persistencia de reservas y compras vencidas (con la conciliación de cobros), relé del outbox (con reintentos de 1, 2 y 4 s ante fallas de SQS) y limpieza de claves de idempotencia (research R8) |
| **Lambda consumidor de pagos** | Procesa `purchase.requested` y `refund.requested` con reintentos de 1, 2 y 4 s y aplica los resultados (research R12) |
| SQS `payments` y su DLQ | Amortigua el pico de cobros y aísla los mensajes agotados |
| RDS Proxy | Multiplexa las conexiones de cientos de contenedores |
| PostgreSQL | Fuente de verdad y garantía final de todas las invariantes |
| Pasarela simulada | Aprueba, rechaza, falla o tarda según el token; idempotente por clave |

**Componentes de la sala** (research R1):

- `routers/turns.py`: HTTP.
- `services/waiting_room.py`: ingreso, proyección, posición, `Retry-After`, ciclo de admisión y
  verificación del acceso.
- `repositories/turns.py` y `repositories/waiting_rooms.py`: SQL.
- El ciclo de admisión corre dentro del ticker.
- La verificación del acceso la invoca `services/reservations.py`.

## Diseño de la sala de espera

### Persistencia de turnos y posición (research R2 y R3)

- Tabla `turns`, con un número de llegada (`queue_number`) de una secuencia global.
- Tabla `waiting_rooms`, con la capacidad, la vigencia del acceso y `admitted_watermark`.
- **Posición = `max(1, queue_number − admitted_watermark)`**: una lectura por clave primaria,
  sin recorrer la fila.
- La posición nunca aumenta (SC-016). Los huecos de la secuencia solo la sobreestiman.

### Asignación de accesos y control de concurrencia (research R4)

Ciclo por partido, cada segundo, en una transacción:

1. Bloquea la fila de `waiting_rooms` (`FOR UPDATE`).
2. Termina los turnos cuya ocupación acabó: acceso vencido sin reserva, reserva confirmada o reserva
   vencida.
3. Cuenta los admitidos.
4. Admite los `capacity − occupied` primeros en espera por `queue_number`, con
   `access_expires_at = now() + access_ttl_seconds`.
5. Avanza la marca y hace commit.

**Solo este ciclo aumenta la ocupación**, y está serializado por partido: nunca hay más accesos
vigentes que la capacidad, aunque corran dos instancias. Los ingresos no tocan la fila de la sala,
así que no compiten con la admisión.

### Autorización segura (research R5)

Al apartar, `services/reservations.py` bloquea **dentro de la misma transacción** el turno vigente
del `sub` del JWT y exige que siga `ADMITTED` según la proyección (no terminado por una compra
confirmada ni por una reserva vencida) y `access_expires_at > now()`. Si falla, responde 403
`waiting-room-access-required`, aunque el aficionado tenga una reserva activa. Con el acceso
vigente se aplican después las reglas de FR-006 (por ejemplo, 409 si ya tiene una reserva activa)
y recién entonces se bloquean los asientos. El cliente no envía ningún token de acceso, así que no hay nada que
falsificar, compartir ni reutilizar.

### Turnos duplicados (research R6)

- Índice `UNIQUE` parcial `(match_id, user_id) WHERE state IN ('WAITING','ADMITTED')`.
- `Idempotency-Key`.
- El ingreso consulta primero el turno vigente y, si un duplicado concurrente choca con el índice,
  relee el turno y responde 200 con él.

### Vencimiento del acceso y liberación (research R7)

- La ocupación se deriva del tiempo. Un lugar queda ocupado como máximo 120 s más 300 s.
- **Sin depender de un proceso periódico**: apartar con el acceso vencido se rechaza, y el estado
  del turno se proyecta con `now()`.
- Del ticker depende solo la vitalidad: liberar el lugar y admitir al siguiente. La alarma de
  admisión detenida cubre su falla.

## Integración con apartar, reserva y compra

```mermaid
sequenceDiagram
    autonumber
    participant F as Aficionado
    participant A as API
    participant DB as PostgreSQL
    participant T as Ticker
    participant Q as SQS payments
    participant P as Consumidor de pagos
    participant G as Pasarela
    F->>A: POST /v1/matches/{id}/turns (Idempotency-Key)
    A->>DB: inserta turno WAITING (queue_number)
    A-->>F: 201 Location + Retry-After
    T->>DB: ciclo de admisión (bloqueo de la sala)
    F->>A: GET turno
    A-->>F: ADMITTED, access_expires_at
    F->>A: POST /v1/matches/{id}/reservations (1 a 4 asientos)
    A->>DB: TX: bloquea turno, verifica acceso, NOWAIT asientos, inserta reserva (now()+300 s), asientos HELD, turno.reservation_id
    A-->>F: 201 recibo + Location
    F->>A: POST /v1/reservations/{id}/purchases (payment_token)
    A->>DB: TX: bloquea reserva vigente, compra PENDING + outbox
    A-->>F: 202 Location
    T->>DB: reclama outbox
    T->>Q: SendMessageBatch purchase.requested
    Q->>P: mensaje
    P->>G: cobro (clave = purchase_id; reintentos 1, 2 y 4 s)
    P->>DB: TX: aprobado y vigente → CONFIRMED, tickets, asientos SOLD
    T->>DB: el turno pasa a ENDED (PURCHASED) y se admite al siguiente
    F->>A: GET /v1/purchases/{id}
    A-->>F: CONFIRMED
```

**Apartar** (research R9): una transacción que hace, en orden:

1. Inserta la clave de idempotencia.
2. Verifica el acceso.
3. Vence en forma diferida la reserva propia ya vencida.
4. Comprueba el tope de 4: entradas más asientos pedidos.
5. Bloquea los asientos con `FOR UPDATE NOWAIT`, en orden de `id`.
6. Comprueba la disponibilidad por tiempo.
7. Inserta la reserva con `expires_at = now() + 300 s`.
8. Marca los asientos `HELD` y vincula la reserva al turno.

Si un asiento está tomado o en disputa, responde 409 `seat-unavailable` y no aparta ninguno.

**Compra** (research R12): `POST` responde 202 y deja la compra `PENDING` con su fila de outbox. El
consumidor cobra **fuera de cualquier transacción**, con la clave de idempotencia `purchase_id` y
reintentos de 1, 2 y 4 s, y aplica el resultado en otra transacción:

| Resultado de la pasarela | Efecto |
|---|---|
| Aprobado y la reserva sigue vigente | Compra y reserva `CONFIRMED` |
| Aprobado, pero la reserva venció | Compra `EXPIRED` y reembolso |
| Rechazado | Compra `REJECTED`; la reserva sigue `ACTIVE` (FR-015) |

Los mensajes agotados van a la DLQ.

**La sala no modifica la reserva**: `reservations` no referencia a `turns`, y ninguna operación de
la sala escribe en `reservations`. El turno termina según el estado de la reserva, nunca al revés.

**Repeticiones**: los `POST` devuelven recibos inmutables, sin estados que dependan del tiempo
(research R10). Así se cumplen a la vez los Principios II y III, y queda resuelto CHK007.

## Endpoints

El contrato completo, con los esquemas, los errores y los tipos de Problem Details, está en
[contracts/http-api.md](./contracts/http-api.md); los eventos de la cola, en
[contracts/queue-events.md](./contracts/queue-events.md).

| Método y ruta | Rol | Respuesta |
|---|---|---|
| `GET /v1/health` | Público | 200 o 503 |
| `POST /v1/matches/{matchId}/turns` | fan | 201 o 200 con `Location` y `Retry-After` |
| `GET /v1/matches/{matchId}/turns/{turnId}` | Dueño | 200 con estado, posición, `access_expires_at`, `server_time` y `Retry-After` |
| `GET /v1/matches/{matchId}/turns` | admin | 200 con `summary` y turnos paginados |
| `POST /v1/matches/{matchId}/reservations` | fan con acceso | 201 con recibo y `Location` |
| `GET /v1/reservations/{reservationId}` · `GET /v1/reservations` | Dueño o admin | 200 |
| `POST /v1/reservations/{reservationId}/purchases` | Dueño | 202 con recibo y `Location` |
| `GET /v1/purchases/{purchaseId}` · `GET /v1/purchases` | Dueño o admin | 200 |

## Escalabilidad y protección ante picos

Resumen de [research R15 a R17 y R21](./research.md#d-escalabilidad-y-protección-ante-picos):

| Mecanismo | Valor |
|---|---|
| WAF por usuario | 300 peticiones cada 5 minutos por token; 2 000 cada 5 minutos por IP |
| Throttling de etapa | 8 000 peticiones/s, ráfaga 4 000 |
| Throttling por ruta | Ingreso 3 000/s; estado del turno 5 000/s; apartar 300/s; comprar 200/s; listados 500/s |
| `Retry-After` en espera | 3 s hasta la posición 1 000; 15 s hasta la 10 000; 60 s más allá. Unas 4 100 consultas/s con 199 000 esperando. |
| Lambda API | Concurrencia reservada 400; concurrencia aprovisionada configurable para la apertura; arm64 con 1 024 MB; timeout 10 s |
| Lambda consumidor | `BatchSize` 1; `MaximumConcurrency` 30; timeout 30 s |
| Lambda ticker | Concurrencia reservada 1; programación cada minuto con un bucle de 1 s; timeout 70 s |
| Conexiones | Pool de 1 a 2 por contenedor, contra RDS Proxy (unas 200 conexiones hacia la base); `SET LOCAL` para evitar el *pinning* |
| Timeouts | `statement_timeout` 2 s en la API y 10 s en los procesos; `lock_timeout` 500 ms; conexión 3 s; `idle_in_transaction` 5 s |
| Base de datos | `db.r6g.2xlarge`: unas 1,6 vCPU en el pico, un 20 % de uso; io2 o Aurora para producción |

**Análisis de capacidad** (Principio IX, detalle en research R21):

| Recurso | Pico estimado | Margen |
|---|---|---|
| Peticiones a la API | ~7 450/s | Límite de cuenta: 10 000/s |
| Lambdas concurrentes de la API | ~125 en promedio, ~250 con variación | Reserva de 400 |
| Transacciones concurrentes en la base | ~25 | ~200 conexiones del proxy |
| CPU de la base | ~1,6 vCPU | 8 vCPU disponibles |
| Cobros en la pasarela | ~30/s (uno por compra) | `MaximumConcurrency` 30 × ~3 cobros/s por consumidor ≈ 100/s; un proveedor real debe admitir al menos esa tasa, o se bajan `MaximumConcurrency` y la capacidad de la sala |

La fila avanza a unas 5,5 a 8 admisiones por segundo, así que vender los 40 000 asientos toma entre
25 y 40 minutos (supuesto de la spec). Subir la capacidad acelera la venta.

**Cuándo escalar**: si la prueba escalada muestra la base por encima del 60 % de CPU, o el p95 del
estado del turno por encima de 300 ms:

1. Primero, una réplica de lectura para el estado del turno.
2. Después, un ticket de espera firmado.
3. Recién al final, ElastiCache.

## Observabilidad

Detalle en research R18.

- **Logs**: JSON de Powertools con `correlation_id`, que viaja de la petición al outbox, de ahí al
  atributo del mensaje SQS y llega al consumidor. Solo identificadores opacos; nunca
  `payment_token`, tokens ni `Authorization`.
- **Métricas de la sala**: `TurnsJoined`, `TurnsWaiting`, `TurnsAdmitted`, `RoomCapacity`,
  `AdmissionsPerCycle`, `AccessExpiredUnused`, `TurnsEnded` (por motivo), `WaitTimeSeconds`,
  `AccessDenied403` y `AdmissionLastSuccessAge`.
- **Métricas del resto del flujo**: reservas creadas, vencidas y confirmadas; conflictos 409;
  compras por estado; reembolsos; reintentos y latencia de la pasarela; atraso del outbox.
- **Métricas nativas de SQS**: cola y DLQ.
- **Trazas**: X-Ray activo en las Lambdas y en la REST API.
- **Alarmas en SAM**:
  - DLQ con mensajes.
  - **Admisión detenida**: hay usuarios esperando y lugares libres, pero no se admite a nadie
    durante 60 s, o `AdmissionLastSuccessAge` supera los 60 s.
  - Outbox con más de 30 s de atraso.
  - Errores 5xx por encima del 1 %.

## Estrategia de pruebas

Detalle en research R19 y R20; comandos y resultados esperados en [quickstart.md](./quickstart.md).

| Tipo | Cobertura mínima |
|---|---|
| Concurrencia | 1 000 por el mismo asiento: 1 éxito y 999 respuestas 409; dos confirmaciones simultáneas: un cobro; capacidad N con M > N ingresos: N admitidos; admisiones y fines de turno concurrentes: nunca más de N; ingreso duplicado en paralelo: un turno |
| Idempotencia | Misma clave en serie y en paralelo; misma clave con otro cuerpo: 422; mensaje SQS duplicado: un efecto |
| Vencimiento | `expires_at` y `access_expires_at` fijados en el pasado en la base, con el ticker detenido |
| Resiliencia | `tok_flaky` (reintentos); `tok_timeout` (DLQ y conciliación); `tok_slow` (reembolso); relé caído; base caída (health 503) |
| Seguridad | Las variantes de 401 (sin token, firma inválida, `alg=none`, `iss` o `aud` incorrectos, token vencido); las de 403 (rol, dueño, sin acceso); 422 por campos desconocidos; 500 sin traza; S608; `pip-audit` |
| Contrato | `openapi.json` regenerado sin diferencias; códigos y `Location` |
| Carga a escala reducida | Locust a 1/10 de la escala de diseño, en dos perfiles, más la verificación de invariantes; es el método de verificación de SC-006, SC-007 y SC-016 |
| Rechazo controlado del exceso (SC-009) | En AWS: revisión del throttling y del WAF en `template.yaml` y una ráfaga contra una etapa desplegada (`scripts/check_throttling.py`). En local, donde no hay API Gateway: 503 `service-unavailable` con `Retry-After` con la base saturada |

## Configuración

| Variable | Valor por defecto | Uso |
|---|---|---|
| `DATABASE_URL` / `DB_SECRET_ARN` | — | Conexión (en local, `.env`; en AWS, Secrets Manager con RDS Proxy) |
| `WAITING_ROOM_DEFAULT_CAPACITY` | 1000 | Capacidad de una sala nueva |
| `WAITING_ROOM_ACCESS_TTL_SECONDS` | 120 | Vigencia del acceso de una sala nueva (FR-034) |
| `POLL_NEAR_SECONDS` / `POLL_MID_SECONDS` / `POLL_FAR_SECONDS` | 3 / 15 / 60 | `Retry-After` según la posición |
| `POLL_NEAR_POSITION` / `POLL_MID_POSITION` | 1000 / 10000 | Cortes de posición |
| `TICK_INTERVAL_SECONDS` | 1 | Período del ticker |
| `PAYMENTS_QUEUE_URL` / `SQS_ENDPOINT_URL` | — | SQS o ElasticMQ |
| `JWT_ISSUER` / `JWT_AUDIENCE` / `JWT_PUBLIC_KEY` o `JWT_JWKS_URL` | — | Validación del JWT (emisor simulado o Cognito) |
| `CORS_ALLOWED_ORIGINS` | — | Lista explícita de orígenes (en local, `http://localhost:4200` para el frontend) |
| `POWERTOOLS_*` | — | Servicio, nivel de log, *namespace* de métricas; el tracer se desactiva en local |

La capacidad y la vigencia de una sala existente se cambian por partido en `waiting_rooms`, sin
redesplegar. La duración de la reserva (300 s) no es configurable: la fija la constitución.

## Estructura del proyecto

### Documentación (esta funcionalidad)

```text
specs/001-venta-entradas-mundial/
├── spec.md
├── plan.md              # Este archivo
├── research.md          # Fase 0
├── data-model.md        # Fase 1
├── quickstart.md        # Fase 1
├── contracts/
│   ├── http-api.md      # Fase 1: API REST v1
│   └── queue-events.md  # Fase 1: eventos de SQS
├── checklists/
│   ├── requirements.md
│   └── concurrencia-seguridad.md
├── tasks.md             # Fase 2 (/speckit-tasks)
└── analysis.md          # /speckit-analyze
```

### Código fuente (raíz del repositorio)

```text
backend/                     # Proyecto Python (uv): API, ticker y consumidor de pagos
├── app/
│   ├── main.py              # App FastAPI: middleware de correlation_id, manejadores de Problem Details
│   ├── config.py            # pydantic-settings
│   ├── db.py                # Pool de psycopg y transacción con SET LOCAL de timeouts
│   ├── security.py          # Validación JWT, roles y dependencias de FastAPI
│   ├── problems.py          # Tipos de Problem Details del catálogo
│   ├── schemas/             # Modelos Pydantic de petición y respuesta (extra="forbid")
│   │   ├── common.py
│   │   ├── turns.py
│   │   ├── reservations.py
│   │   └── purchases.py
│   ├── routers/             # HTTP: sin acceso a la base
│   │   ├── health.py
│   │   ├── turns.py
│   │   ├── reservations.py
│   │   └── purchases.py
│   ├── services/            # Reglas de negocio y límites de transacción: sin FastAPI
│   │   ├── waiting_room.py  # Ingreso, proyección, posición, Retry-After, admisión, verificación del acceso
│   │   ├── reservations.py  # Apartar (constante RESERVATION_TTL = 300 s)
│   │   ├── purchases.py     # Confirmar y aplicar el resultado del pago
│   │   ├── payments.py      # Procesamiento de purchase.requested y refund.requested
│   │   ├── retry.py         # Esperas de 1, 2 y 4 s con máximo de 3 reintentos
│   │   ├── idempotency.py
│   │   ├── outbox.py        # Relé: reclamar, enviar y marcar
│   │   └── maintenance.py   # Pasos del ticker
│   ├── repositories/        # SQL parametrizado: sin reglas de negocio
│   │   ├── waiting_rooms.py
│   │   ├── turns.py
│   │   ├── seats.py
│   │   ├── reservations.py
│   │   ├── purchases.py
│   │   ├── tickets.py
│   │   ├── idempotency.py
│   │   └── outbox.py
│   ├── integrations/
│   │   ├── payment_gateway.py   # Pasarela simulada, determinista por token
│   │   └── sqs.py
│   └── handlers/            # Adaptadores delgados de Lambda
│       ├── api.py           # Mangum
│       ├── payments_consumer.py # SQS con ReportBatchItemFailures
│       └── ticker.py        # Programado: bucle de 1 s durante ~55 s
├── migrations/              # SQL numerado (dbmate)
├── seed/                    # Partido de prueba con zonas, asientos y sala
├── scripts/                 # issue_token.py, export_openapi.py, check_invariants.py, local_sqs_poller.py,
│                            # check_throttling.py y demos (demo_flow, demo_contention, demo_waiting_room)
├── tests/
│   ├── unit/
│   ├── integration/         # API contra PostgreSQL real
│   ├── concurrency/
│   ├── security/
│   ├── contract/
│   ├── resilience/          # DLQ, relé detenido, base caída
│   ├── support/             # Tokens, fábricas, concurrencia, admisión a la sala
│   └── load/                # locustfile.py (perfiles A y B)
├── Dockerfile               # Etapas runtime (API, ticker y consumidor) y dev (pruebas y calidad en Linux)
├── pyproject.toml           # Dependencias y grupos server, dev y load
└── uv.lock
infra/elasticmq.conf         # Colas y DLQ de ElasticMQ (también las de pruebas)
frontend/                    # Angular mínimo y opcional (perfil frontend de compose)
contracts/openapi.json       # Generado desde FastAPI y versionado
docs/architecture.md         # Diagrama de arquitectura y modelo de datos
ai/                          # Evidencia de uso de IA
template.yaml                # AWS SAM
docker-compose.yml           # db, migrate, sqs, sqs-ui, api, ticker, payments-consumer; tests (perfil test); locust (perfil load); frontend (perfil frontend)
.env.example
.gitattributes               # eol=lf: los mismos archivos se usan en los contenedores Linux
api.http                     # Colección para probar la API
README.md
```

**Decisión de estructura**: un solo proyecto Python, en `backend/`, con las capas del Principio VII.
Las rutas `app/`, `tests/`, `scripts/`, `migrations/` y `seed/` de tasks.md son relativas a esa
carpeta. Las tres Lambdas comparten el paquete `app/` y solo cambia el handler, así que el mismo código corre en local
(uvicorn y procesos en bucle) y en AWS. El frontend vive aparte, en `frontend/`, y solo usa la API
pública.

**Orden sugerido para `/speckit-tasks`**: Setup → Foundational (esquema, auth, Problem Details,
idempotencia, outbox, esqueleto del ticker) → US1 apartar → US2 comprar → US3 consultar → US4
vencimiento → US5 sala → Polish (SAM, carga, README, `/ai`).

La verificación del acceso se agrega a apartar en US5. Desde ese momento, las pruebas de US1 a US4
deben usar un fixture que admita al aficionado antes de apartar.

## Constitution Check (después del diseño)

| Principio | Comprobación sobre el diseño | Estado |
|---|---|---|
| I | `tickets UNIQUE (match_id, seat_id)` en [data-model.md](./data-model.md); orden de bloqueo documentado (sala → turno → reserva → compra → asientos → entradas); relé del outbox y consumidor sin red dentro de las transacciones; ningún uso del reloj de la aplicación en las decisiones | ✅ |
| II | `expires_at` en el mismo `INSERT` con `CHECK`; proyecciones de `ACTIVE` a `EXPIRED` en todas las lecturas; recibos con `expires_at`; `GET` con `server_time`; `CANCELLED` en el esquema, sin transición (desviación registrada) | ✅ con desviación registrada |
| III | Tabla `idempotency_keys` con PK `(user_id, key)`, huella, recibo y 24 h; concurrente con la misma clave: espera y 409 al agotar el `lock_timeout`; contrato de eventos con consumidor idempotente; reintentos y DLQ especificados; el relé reintenta SQS con 1, 2 y 4 s | ✅ |
| IV | [contracts/http-api.md](./contracts/http-api.md) completo, en plural y anidado; 201, 202 y 200 con `Location`; catálogo de Problem Details; cursores | ✅ |
| V | 403 `waiting-room-access-required` y `forbidden` separados de 401; `payment_token` nunca se devuelve ni se registra; un usuario con dos roles se trata como admin | ✅ |
| VI | Métricas de la sala, alarma de admisión detenida y `correlation_id` en los atributos de SQS | ✅ |
| VII | Estructura por capas; una sola implementación concreta de la pasarela, sin interfaz; sin abstracciones especulativas | ✅ |
| VIII | Pruebas de la sala y de vencimiento manipulando `expires_at` y `access_expires_at` en la base | ✅ |
| IX | Sala en PostgreSQL; `UNIQUE` parcial de turnos; admisión serializada; validación en `services/` dentro de la transacción y sin excepciones (sin acceso vigente, 403 aunque haya una reserva activa); `reservations` no referencia a la sala; análisis de capacidad en research R21, con los límites de la pasarela | ✅ |

**Resultado**: pasa, con una desviación registrada del Principio II (la transición a `CANCELLED`,
fuera de alcance en la spec). No se modificaron los principios de consistencia transaccional ni de
idempotencia. La tensión entre los Principios II y III al repetir una petición
se resolvió con el diseño (recibos inmutables), no con una enmienda.

## Complexity Tracking

| Pieza fuera de las Restricciones técnicas o desviación | Por qué hace falta | Alternativa más simple descartada y por qué |
|---|---|---|
| AWS WAF (WebACL con reglas basadas en tasa por encabezado `Authorization` y por IP, asociado a la etapa de la REST API) | FR-027 exige limitar la frecuencia **por aficionado**, para que nadie acapare la capacidad, y SC-009 exige rechazar el exceso de forma controlada. Además, un cliente que ignora `Retry-After` multiplicaría la carga de consultas de posición. | El throttling de API Gateway es global o por ruta, no por usuario. Los planes de uso limitan por clave de API, no por JWT. Un limitador en la aplicación necesita estado compartido: en PostgreSQL agregaría una escritura por petición (~7 450/s) y en Redis, otro almacén. WAF no requiere código y se configura en SAM. En local no existe; el README lo declara. |
| Desviación del Principio II: la reserva tiene el estado `CANCELLED`, pero no la transición `ACTIVE → CANCELLED` por decisión del dueño | La spec deja fuera de alcance soltar asientos antes del vencimiento (opcional del caso), y el plazo es de un día. Cancelar no liberaría los asientos antes de `expires_at` (Principio II), así que no cambia la disponibilidad ni afecta la cero sobreventa. El estado ya existe en el esquema, para agregar la transición después sin migrar datos. | Implementar la cancelación: un endpoint, una transición condicional, la métrica de reservas canceladas, la prueba de que los asientos siguen bloqueados hasta `expires_at` y la regla de qué pasa con el turno. No aporta a ningún escenario de la spec; el README la declara como siguiente paso. |

## Hallazgos para la especificación

1. **Agotamiento de entradas (no definido en la spec)**. Cuando se venden los 40 000 asientos,
   más de 150 000 aficionados seguirían esperando y siendo admitidos sin nada que comprar. La
   propuesta tiene tres partes:
   - un estado "agotado" de la sala, que termina los turnos en espera con el motivo `SOLD_OUT`;
   - rechazar los ingresos nuevos con 409;
   - pausar las admisiones mientras no quede ningún asiento disponible.

   La pausa contradice el texto literal de FR-036, así que requiere actualizar la spec
   (`/speckit-specify` o `/speckit-clarify`) antes de `/speckit-tasks`. El diseño la admite con una
   columna `status` en `waiting_rooms` y el motivo `SOLD_OUT` en `turns`.
2. **Decisiones del plan que conviene llevar a la spec**, para mantener la trazabilidad (ítems de
   [checklists/concurrencia-seguridad.md](./checklists/concurrencia-seguridad.md)):

   | Decisión | Ítems |
   |---|---|
   | 409 `purchase-already-exists` para la segunda pestaña | CHK002 |
   | Recibos inmutables y definición de "mismo resultado" (ya en FR-008) | CHK007, CHK008 |
   | Clave de idempotencia por usuario, durante 24 h, con 409 si sigue en proceso | CHK010 a CHK012 |
   | Estado del reembolso visible | CHK020, CHK021 |
   | 403 para "sin acceso" | CHK024 |
   | Un usuario con dos roles se trata como admin (ya en FR-028) | CHK026 |
   | 403 para un recurso ajeno y 404 para uno inexistente | CHK028 |
   | El turno solo lo consulta su dueño (ya en FR-033 y SC-010) | CHK029 |
   | Umbrales del WAF | CHK034 |
   | Método de verificación por carga reducida | CHK039 |
3. **Posición con varios partidos a la vez**: es exacta con un partido en venta y una cota
   superior con varios (research R3). Es aceptable para el caso; la secuencia por partido queda
   como siguiente paso.
4. **FR-027 en local**: WAF no existe en `docker compose`, así que el límite por usuario solo se
   aplica en AWS.

## Riesgos

| Riesgo | Mitigación |
|---|---|
| Arranque en frío al abrir la venta | Concurrencia aprovisionada configurable y paquete chico (sin ORM, dbmate fuera del paquete) |
| Ráfaga de escrituras en el ingreso masivo | Throttling de 3 000/s en el ingreso; io2 o Aurora en producción; validación con la prueba escalada |
| El ticker es la única fuente de admisiones | Seguro en paralelo; alarma de admisión detenida; la corrección no depende de él |
| Lugares desperdiciados por quienes abandonan | Plazo de 2 minutos para apartar; un latido del cliente como mejora futura |
| Plazo del caso (1 día) | Las historias en orden de prioridad (US1 a US4 primero, US5 después); lo que no se implemente se declara en el README |
