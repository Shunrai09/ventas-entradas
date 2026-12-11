---

description: "Lista de tareas de la venta de entradas para un partido del Mundial"
---

# Tareas: Venta de entradas para un partido del Mundial

**Entrada**: documentos de diseño de `specs/001-venta-entradas-mundial/`

**Requisitos previos**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md),
[data-model.md](./data-model.md), [contracts/](./contracts/), [quickstart.md](./quickstart.md)

**Pruebas**: incluidas, porque las exigen la constitución (Principio VIII) y el pedido. En cada
historia se escriben primero y deben fallar antes de implementar. Corren contra el PostgreSQL real
de `docker compose`, sin mocks de la base; solo la pasarela de pago es simulada.

**Organización**: Setup y Foundational primero; luego una fase por historia, en el orden de
prioridad de la spec (US1 a US5); al final, Polish.

## Formato: `[ID] [P?] [Historia] Descripción`

- **[P]**: se puede hacer en paralelo con las demás tareas [P] de su sección (archivos distintos,
  sin depender de una tarea pendiente de esa sección).
- **[USn]**: historia de usuario de [spec.md](./spec.md) a la que pertenece la tarea.
- Las rutas son relativas a la raíz del repositorio y siguen la estructura de [plan.md](./plan.md).
  El código Python vive en `backend/`: las rutas `app/`, `tests/`, `scripts/`, `migrations/`,
  `seed/`, `pyproject.toml`, `uv.lock` y `Dockerfile` son relativas a esa carpeta, y los comandos
  `uv run` se ejecutan desde ella. `contracts/`, `docs/`, `ai/`, `infra/` y `docker-compose.yml`
  están en la raíz.

## Reglas para todas las tareas

- Cada campo con restricciones se cita como `data-model.md` y `Entidad.campo`. La regla canónica
  está allí y las tareas no la repiten.
- Las pruebas de vencimiento mueven `expires_at` o `access_expires_at` en la base. Nunca usan
  `sleep` ni simulan el reloj de la aplicación.
- Toda transacción respeta el orden de bloqueo de data-model.md y no hace llamadas de red.
- Todo `POST` pasa por el servicio de idempotencia (T024) y devuelve un recibo inmutable
  (research R10).
- Todo error es un Problem Details con un tipo del catálogo de
  [contracts/http-api.md](./contracts/http-api.md).
- Ningún log ni respuesta incluye `payment_token`, el JWT ni `Authorization`.

---

## Fase 1: Setup (infraestructura compartida)

**Propósito**: inicializar el proyecto, las herramientas y el entorno local.

- [X] T001 Crear la estructura de carpetas de plan.md, con `__init__.py` en cada paquete. En `backend/`: `app/` con `schemas/`, `routers/`, `services/`, `repositories/`, `integrations/` y `handlers/`; `tests/` con `unit/`, `integration/`, `concurrency/`, `security/`, `contract/`, `resilience/`, `load/` y `support/`; `migrations/`, `seed/` y `scripts/`. En la raíz: `infra/`, `contracts/`, `docs/` y `ai/`
- [X] T002 Crear `pyproject.toml` (Python 3.12, gestionado con uv) con las dependencias de ejecución (fastapi, pydantic v2, pydantic-settings, mangum, psycopg[binary], psycopg-pool, pyjwt[crypto], boto3, aws-lambda-powertools[tracer]), el grupo `server` con uvicorn, el grupo `dev` con pytest, httpx, ruff, mypy, pip-audit, cfn-lint y los stubs de boto3 para SQS, y el grupo `load` con locust; generar `uv.lock`
- [X] T003 Configurar en `pyproject.toml` ruff (líneas de 100; reglas `E`, `F`, `I`, `B` y `S`, con `S608` activa), `mypy --strict` sobre `app/` con el plugin de pydantic, y pytest (`testpaths = tests`; marcadores `concurrency`, `resilience` y `load`; `load` excluido por defecto)
- [X] T004 [P] Agregar a `.gitignore` `.env`, `.dev-keys/`, `.venv/`, las cachés y `frontend/node_modules/`; crear `.gitattributes` con `eol=lf`; crear `.env.example` con todas las variables de la tabla Configuración de plan.md, más `DB_POOL_MIN_SIZE`, `DB_POOL_MAX_SIZE`, `JWT_PUBLIC_KEY_FILE` y `GATEWAY_SLOW_DELAY_SECONDS`
- [X] T005 [P] Crear `Dockerfile` multietapa (python:3.12-slim, con la versión de uv que generó el lock y `uv sync --locked`) y su `.dockerignore`. Etapa `runtime`, sin el grupo `dev` y con usuario no root, que comparten la API, el ticker y el consumidor de pagos; etapa `dev`, con las herramientas de calidad, para correr las pruebas en Linux
- [X] T006 [P] Crear `infra/elasticmq.conf` según [contracts/queue-events.md](./contracts/queue-events.md): `payments` (`VisibilityTimeout` 180 s, redirección a `payments-dlq` con `maxReceiveCount` 3), `payments-dlq`, y las colas de pruebas `payments-test` y `payments-test-dlq` con visibilidad de 2 s
- [X] T007 Crear `docker-compose.yml` con credenciales solo de desarrollo y el endpoint de SQS en `SQS_ENDPOINT_URL`:
  - `db` (PostgreSQL 16 en el puerto 5433, healthcheck y volumen) y `migrate` (dbmate: aplica `backend/migrations/` y termina).
  - `sqs` (ElasticMQ en el puerto 9324, monta `infra/elasticmq.conf`) y `sqs-ui` (su interfaz web en el 9325).
  - `api` (`uvicorn app.main:app` en el puerto 8000), `payments-consumer` (`scripts/local_sqs_poller.py`) y `ticker` (`python -m app.handlers.ticker`), con la etapa `runtime` y `.dev-keys/` montado de solo lectura.
  - `tests` (perfil `test`, etapa `dev`, monta `./backend` y `./contracts`, y usa la cola `payments-test`).
- [X] T008 [P] Crear `scripts/issue_token.py`: genera un par RSA de desarrollo en `.dev-keys/` (en la raíz del repositorio) si falta y emite un JWT RS256 con `sub`, `cognito:groups` (`fan`, `admin` o ambos), `iss`, `aud` y `exp` de 1 hora (research R23)
- [X] T009 [P] Crear `ai/README.md` con la estructura de los seis puntos de la constitución y registrar las fases de Spec Kit ya cerradas (constitución v1.1.0, especificación, aclaraciones, plan, checklist, tareas y análisis): herramientas y modelos usados, prompts clave, `CLAUDE.md` y las propuestas de la IA corregidas o rechazadas hasta ahora, con cómo se verificaron
- [X] T010 Cerrar Setup: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy --strict app` y `docker compose config` sin errores; `db` y `sqs` levantados y verificados; registrar la fase en `ai/README.md`. El commit de la fase lo hace el autor.

---

## Fase 2: Foundational (prerrequisitos bloqueantes)

**Propósito**: esquema, núcleo de la API, idempotencia, outbox, ticker e infraestructura de
pruebas, que necesitan todas las historias.

**⚠️ CRÍTICO**: ninguna historia empieza antes de que termine esta fase.

### Esquema y datos iniciales

- [X] T011 [P] Crear `migrations/20261211000001_catalog.sql` (formato dbmate, con `-- migrate:up` y `-- migrate:down`) con las tablas de data-model.md `matches` (`matches.id`, `matches.name`, `matches.venue`, `matches.starts_at`) y `zones` (`zones.id`, `zones.match_id`, `zones.name`, `zones.price`), con sus `CHECK`, `UNIQUE` y claves foráneas
- [X] T012 [P] Crear `migrations/20261211000002_reservations_and_seats.sql` con las tablas de data-model.md `reservations` (`reservations.id`, `reservations.match_id`, `reservations.user_id`, `reservations.status`, `reservations.created_at`, `reservations.expires_at`, `reservations.confirmed_at`, `reservations.expired_at`), `seats` (`seats.id`, `seats.match_id`, `seats.zone_id`, `seats.row_label`, `seats.seat_number`, `seats.status`, `seats.reservation_id`, `seats.hold_expires_at`) y `reservation_seats` (`reservation_seats.reservation_id`, `reservation_seats.seat_id`, `reservation_seats.price`), con los `CHECK` de coherencia, el `UNIQUE` parcial de una reserva activa y todos los índices justificados
- [X] T013 [P] Crear `migrations/20261211000003_purchases_and_tickets.sql` con las tablas de data-model.md `purchases` (`purchases.id`, `purchases.reservation_id`, `purchases.user_id`, `purchases.amount`, `purchases.payment_token`, `purchases.status`, `purchases.status_reason`, `purchases.payment_attempted`, `purchases.payment_reference`, `purchases.refund_status`, `purchases.created_at`, `purchases.finalized_at`) y `tickets` (`tickets.id`, `tickets.match_id`, `tickets.seat_id`, `tickets.user_id`, `tickets.purchase_id`, `tickets.created_at`), incluidos el `UNIQUE` parcial de compra no rechazada, `UNIQUE (match_id, seat_id)` y sus índices
- [X] T014 [P] Crear `migrations/20261211000004_idempotency_and_outbox.sql` con las tablas de data-model.md `idempotency_keys` (`idempotency_keys.user_id`, `idempotency_keys.key`, `idempotency_keys.operation`, `idempotency_keys.request_fingerprint`, `idempotency_keys.response_status`, `idempotency_keys.response_location`, `idempotency_keys.response_body`, `idempotency_keys.created_at`, `idempotency_keys.expires_at`) y `outbox` (`outbox.id`, `outbox.event_id`, `outbox.event_type`, `outbox.aggregate_id`, `outbox.payload`, `outbox.correlation_id`, `outbox.created_at`, `outbox.claimed_until`, `outbox.sent_at`), con sus índices
- [X] T015 [P] Crear `seed/seed.sql`, idempotente (`ON CONFLICT DO NOTHING`): un partido con identificador fijo, tres zonas con precio y 40 000 asientos generados con `generate_series`, con etiquetas de fila y número deterministas
- [X] T016 Completar el servicio `migrate` de `docker-compose.yml`, creado en Setup: después de `dbmate --wait up`, cargar `seed/seed.sql` con el `psql` de la misma imagen (montar `backend/seed/`) y terminar con código 0. `api`, `ticker` y `payments-consumer` ya dependen de que termine con éxito

### Núcleo de la aplicación

- [X] T017 [P] Crear `app/config.py` con `Settings` (pydantic-settings) y `get_settings()` en caché: todas las variables de T004, incluidos los valores por defecto de data-model.md `waiting_rooms.capacity` (`WAITING_ROOM_DEFAULT_CAPACITY` = 1000) y `waiting_rooms.access_ttl_seconds` (`WAITING_ROOM_ACCESS_TTL_SECONDS` = 120), los cortes de `Retry-After` (`POLL_*`) y los timeouts de research R17
- [X] T018 [P] Crear `app/problems.py`: el catálogo de tipos de contracts/http-api.md (tipo, título, estado y siguiente paso), la excepción `ProblemError` con extensiones y encabezados, y el armado de `application/problem+json` con `instance` y `correlation_id`
- [X] T019 [P] Crear `app/observability.py`: Logger, Metrics (EMF) y Tracer de Powertools; el `correlation_id` en una contextvar; un filtro que quita de todo log `payment_token` (data-model.md `purchases.payment_token`), `authorization` y los tokens; el tracer, desactivable por variable de entorno
- [X] T020 [P] Crear `app/db.py` (depende de T017): pool de psycopg creado fuera del handler, de forma diferida, con `connect_timeout` de 3 s, y el administrador de contexto `transaction(kind)`, que aplica `SET LOCAL statement_timeout` (2 s en la API, 10 s en los procesos), `lock_timeout` de 500 ms e `idle_in_transaction_session_timeout` de 5 s (research R17)
- [X] T021 [P] Crear `app/security.py` (depende de T017 y T018):
  - Valida el JWT con RS256 fijo, rechaza `alg=none` y HS256, y comprueba `exp`, `iss` y `aud`.
  - Toma la clave pública de `JWT_PUBLIC_KEY`, de `JWT_PUBLIC_KEY_FILE` (leída al primer uso) o del JWKS de Cognito, guardado en caché.
  - El rol sale de `cognito:groups`; un usuario con los dos grupos se trata como `admin`.
  - Dependencias: `get_current_user` (401 `unauthorized` con `WWW-Authenticate: Bearer`), `require_fan`, `require_admin` y `ensure_owner_or_admin` (403 `forbidden`, sin datos del recurso).
- [X] T022 [P] Crear `app/schemas/common.py` (depende de T018): modelo base con `extra="forbid"`; página genérica `{items, next_cursor}`; cursor opaco (base64url de `created_at` e `id`; uno alterado da 422); `limit` de 1 a 100, con 20 por defecto; y el modelo de Problem Details para OpenAPI
- [X] T023 [P] Crear `app/repositories/idempotency.py`:
  - Inserta la clave al inicio de la transacción con una respuesta provisional que se reemplaza antes del commit (data-model.md `idempotency_keys.response_status`, `idempotency_keys.response_body`).
  - Lee una clave guardada y completa su respuesta.
  - Borra las claves vencidas según `idempotency_keys.expires_at`.
- [X] T024 Crear `app/services/idempotency.py` (depende de T020 y T023):
  - Valida el encabezado `Idempotency-Key` (data-model.md `idempotency_keys.key`); si falta o está mal formado, responde 422 `validation-error`.
  - Calcula la huella SHA-256 de la operación y del cuerpo normalizado (`idempotency_keys.request_fingerprint`).
  - Resuelve la repetición: con la misma huella devuelve el recibo guardado tal cual; con otra huella, 422 `idempotency-key-mismatch`; si se agota el `lock_timeout`, 409 `idempotency-key-in-progress`.
  - Solo guarda los éxitos.
- [X] T025 [P] Crear `app/routers/health.py` con `GET /v1/health`, sin autenticación: `SELECT 1` por el pool; responde 200 `{"status": "ok"}` o 503 `service-unavailable`, sin detalles internos
- [X] T026 Crear `app/main.py` con la aplicación FastAPI:
  - Middleware de `X-Correlation-ID`: lo lee de la petición o lo genera, y siempre lo devuelve.
  - Manejadores de errores:
    - `ProblemError`.
    - Validación: 422 `validation-error` con `errors[]` (`loc` y `msg`).
    - 404 y 405 de Starlette.
    - Errores de conexión, sentencia cancelada por timeout o pool agotado: 503 `service-unavailable` con `Retry-After`, sin reintentar dentro de la petición (FR-026).
    - Cualquier otra excepción: 500 `internal-error` sin traza, registrada con el `correlation_id`.
  - CORS con `CORS_ALLOWED_ORIGINS`.
  - Registra el router de salud.
- [X] T027 Crear `app/handlers/api.py`: `Mangum(app)`, con el contexto de Lambda en el Logger y el Tracer y sin lógica propia
- [X] T028 Crear `scripts/export_openapi.py`, que escribe `contracts/openapi.json` desde la aplicación FastAPI con las respuestas de error documentadas como Problem Details, y generar la primera versión (Principio IV)

### Outbox y ticker (el mismo código en local y en Lambda)

- [X] T029 [P] Crear `app/services/retry.py`: ejecución con esperas de 1, 2 y 4 s y un máximo de 3 reintentos, solo para errores transitorios (timeout, conexión, 5xx, throttling), con la espera inyectable y el nombre de la dependencia en cada log de reintento. La usan el relé del outbox (SQS) y el consumidor de pagos, que emite `PaymentRetries` (Principio III).
- [X] T030 [P] Crear `app/integrations/sqs.py`: cliente boto3 de SQS con `SQS_ENDPOINT_URL` opcional y `send_batch` de hasta 10 mensajes con los atributos `event_type` y `correlation_id`, que devuelve los identificadores aceptados
- [X] T031 [P] Crear `app/repositories/outbox.py`:
  - Inserta un evento (data-model.md `outbox.event_id`, `outbox.event_type`, `outbox.aggregate_id`, `outbox.payload`, `outbox.correlation_id`).
  - Reclama hasta 100 pendientes con `FOR UPDATE SKIP LOCKED` y fija `outbox.claimed_until`.
  - Marca `outbox.sent_at` y mide la antigüedad del pendiente más viejo.
- [X] T032 Crear `app/services/outbox.py` (depende de T029, T030 y T031) con el relé de research R13 en tres pasos: reclamar en una transacción, enviar sin transacción abierta y marcar en otra transacción. Las fallas transitorias de SQS se reintentan con `services/retry.py` (1, 2 y 4 s, máximo 3); si se agotan, las filas quedan para un reclamo posterior, cuando vence `outbox.claimed_until` (Principio III). El cuerpo sigue contracts/queue-events.md, sin datos de pago. Emite las métricas `OutboxBacklog` y `OutboxOldestAgeSeconds`.
- [X] T033 Crear `app/services/maintenance.py` con `run_tick()` (research R8):
  - Ejecuta una lista ordenada y explícita de pasos, cada uno en su propia transacción. Si un paso falla, lo registra y sigue con los demás.
  - Pasos iniciales: el relé del outbox en cada vuelta y el borrado de claves de idempotencia vencidas cada 60 s.
  - US2, US4 y US5 agregan sus pasos a esta lista.
- [X] T034 Crear `app/handlers/ticker.py`, con el mismo código para Lambda y para local:
  - `handler(event, context)` repite `run_tick()` cada `TICK_INTERVAL_SECONDS` hasta que quedan menos de 15 s de la invocación.
  - `main()` (`python -m app.handlers.ticker`) repite sin fin y se detiene con SIGTERM.
- [X] T035 Comprobar que el servicio `ticker` de `docker-compose.yml`, creado en Setup, arranca con `python -m app.handlers.ticker` después de `migrate` y registra un ciclo por segundo

### Infraestructura de pruebas

- [X] T036 Crear `tests/conftest.py`:
  - Base `ventas_test` en el PostgreSQL de compose, creada y migrada al iniciar la sesión (aplica las secciones `migrate:up` en orden).
  - `TRUNCATE … RESTART IDENTITY CASCADE` entre pruebas.
  - Par de claves RSA de prueba inyectado en `Settings`.
  - Colas `payments-test` purgadas entre pruebas.
  - Servidor uvicorn real en un hilo, con un pool de 50 conexiones, y un cliente httpx contra él.
- [X] T037 [P] Crear `tests/support/auth.py`: tokens válidos por `sub` y rol; encabezados con una `Idempotency-Key` nueva o dada; y tokens inválidos (vencido, firma ajena, `alg=none`, `iss` o `aud` incorrectos, sin grupos)
- [X] T038 [P] Crear `tests/support/factories.py`: partido con zonas y asientos parametrizables; entradas ya compradas para un aficionado; funciones que vencen una reserva en la base (data-model.md `reservations.expires_at` y `seats.hold_expires_at` en el pasado) y que cuentan filas por estado
- [X] T039 [P] Crear `tests/support/concurrency.py`: lanza N llamadas con hilos, una barrera de arranque y un cliente HTTP por hilo, y devuelve los resultados para verificarlos contra la base

### Pruebas de la base

- [X] T040 [P] Crear `tests/unit/test_retry.py`: esperas de 1, 2 y 4 s con una función de espera inyectada; corte tras 3 reintentos; se reintentan timeouts, errores de conexión, 5xx y throttling, pero no los errores no transitorios
- [X] T041 [P] Crear `tests/unit/test_security.py`:
  - Un token válido se acepta.
  - Se rechazan `alg=none`, HS256 firmado con la clave pública, una firma ajena, un `iss` o `aud` incorrecto y un token vencido.
  - Roles: `fan`, `admin`, los dos (se trata como `admin`) y ninguno (403).
- [X] T042 [P] Crear `tests/unit/test_idempotency.py`: la huella no cambia con el orden de las claves ni con los espacios, y cambia con otro cuerpo u otra ruta; longitudes válidas e inválidas de la clave (data-model.md `idempotency_keys.key`)
- [X] T043 [P] Crear `tests/unit/test_pagination.py`: el cursor se codifica y decodifica sin cambios; un cursor alterado da 422; un `limit` fuera de 1 a 100 da 422
- [X] T044 [P] Crear `tests/integration/test_health_and_problems.py`:
  - `GET /v1/health` responde 200 sin token.
  - `X-Correlation-ID` se devuelve, o se genera si no vino.
  - Una ruta inexistente responde 404 como Problem Details.
  - Un error forzado en una ruta solo de prueba responde 500 `internal-error` sin traza y con `correlation_id`.
  - Un campo desconocido responde 422 `validation-error`.
- [X] T045 [P] Crear `tests/integration/test_outbox_relay.py`, contra ElasticMQ:
  - Los eventos llegan con los atributos y el cuerpo del contrato, sin datos de pago.
  - Dos relés en paralelo publican cada evento una sola vez.
  - Si el relé cae entre enviar y marcar, el evento se reenvía cuando vence `outbox.claimed_until`.
  - Una falla transitoria de SQS se reintenta con esperas de 1, 2 y 4 s; si se agotan los reintentos, el evento se publica en un reclamo posterior.
- [X] T046 [P] Crear `tests/integration/test_ticker.py`: un paso que falla no detiene a los demás; la limpieza borra solo las claves vencidas; con un contexto simulado, el handler de Lambda termina antes del margen de 15 s
- [X] T047 [P] Crear `tests/contract/test_openapi_snapshot.py` (depende de T028): regenera el documento OpenAPI desde la aplicación y falla si difiere de `contracts/openapi.json` (Principio IV). Cada fase vuelve a generar el archivo al agregar rutas.
- [X] T048 Cerrar Foundational: puerta de calidad completa (`ruff check`, `ruff format --check`, `mypy --strict app`, `pytest -m "not load"`, `pip-audit` y `tests/contract/test_openapi_snapshot.py`), revisión de cumplimiento con la constitución y registro de hallazgos y correcciones en `ai/README.md`

**Punto de control**: la base está lista. `uv run pytest -m "not load"` pasa y
`docker compose up` levanta postgres, migrate, elasticmq, api y ticker.

---

## Fase 3: Historia 1 - Apartar asientos por 5 minutos (P1) 🎯 MVP

**Objetivo**: un aficionado aparta de 1 a 4 asientos por zona, fila y número durante exactamente
5 minutos, todo o nada, sin sobreventa y con el límite de 4 asientos por aficionado y partido.

**Prueba independiente**: un aficionado aparta 2 asientos y recibe `expires_at`; otro intenta
apartar uno de ellos y recibe 409; 1 000 aficionados a la vez por el mismo asiento dan
exactamente 1 éxito.

### Pruebas de la Historia 1 ⚠️

> Se escriben primero y deben fallar antes de implementar.

- [X] T049 [P] [US1] Crear `tests/support/flows.py` con `hold(client, sub, match_id, seats, key=None)`, que aparta por la API y devuelve la respuesta. Las pruebas de US2 a US4 apartan con esta función.
- [X] T050 [P] [US1] Crear `tests/contract/test_reservations_contract.py`:
  - `POST /v1/matches/{matchId}/reservations` responde 201 con `Location` y exactamente los campos del recibo de contracts/http-api.md, sin estado.
  - Responde 422 con más de 4 asientos, con asientos repetidos, con `number` ≤ 0, con campos desconocidos o sin `Idempotency-Key`.
  - Todo error es `application/problem+json` con un tipo del catálogo.
- [X] T051 [P] [US1] Crear `tests/integration/test_hold_seats.py`:
  - `expires_at − created_at` es de 300 s exactos, medido en la base.
  - Un asiento apartado por otro aficionado da 409 `seat-unavailable` con `unavailable_seats`.
  - Todo o nada: al pedir 3 asientos con uno tomado, ninguno queda `HELD` y no se crea la reserva.
  - Un asiento, zona o partido inexistente, o un asiento de otro partido, da 404 con `unknown_seats`.
  - Un asiento `HELD` con `hold_expires_at` vencido se puede apartar.
- [X] T052 [P] [US1] Crear `tests/integration/test_hold_limits.py` (FR-006):
  - Una segunda reserva activa en el partido da 409 `active-reservation-exists` con `reservation_url`.
  - Con 3 entradas compradas, pedir 2 asientos da 409 `ticket-limit-exceeded` (`limit` 4, `current` 3).
  - Con 2 entradas, pedir 2 asientos da 201.
  - Una reserva propia vencida en la base no impide apartar de nuevo.
- [X] T053 [P] [US1] Crear `tests/integration/test_hold_idempotency.py`:
  - La misma clave con el mismo cuerpo, en serie, devuelve el mismo código, el mismo `Location` y el mismo recibo, y crea una sola reserva.
  - La misma clave en 10 hilos crea una sola reserva; cada respuesta es ese mismo recibo o 409 `idempotency-key-in-progress`.
  - La misma clave con otro cuerpo da 422 `idempotency-key-mismatch`.
  - Un 409 no guarda la clave: repetirla después de liberar el asiento crea la reserva.
  - La misma clave usada por otro aficionado crea otro recurso.
- [X] T054 [P] [US1] Crear `tests/concurrency/test_same_seat.py` (marcador `concurrency`):
  - SC-001: 1 000 aficionados distintos piden el mismo asiento a la vez y obtienen exactamente 1 respuesta 201 y 999 respuestas 409 `seat-unavailable`, sin ninguna 5xx.
  - En la base queda un solo `seats.reservation_id` y una sola fila de `reservation_seats` para ese asiento.
  - 200 pares de pedidos cruzados (`[A, B]` contra `[B, A]`) terminan sin interbloqueos ni errores 500.
- [X] T055 [P] [US1] Crear `tests/security/test_hold_security.py`:
  - Sin token, con firma inválida, con `alg=none`, con un `iss` o `aud` incorrecto o con un token vencido: 401 `unauthorized` con `WWW-Authenticate: Bearer`.
  - Con el rol `admin`: 403 `forbidden` (FR-022).
  - En ningún caso se crea una reserva.

### Implementación de la Historia 1

- [X] T056 [P] [US1] Crear `app/schemas/reservations.py`: `SeatRef` (`zone`, `row`, `number` > 0), el pedido de 1 a 4 asientos sin repetidos y el recibo de contracts/http-api.md, con `amount` como decimal en texto (data-model.md `reservation_seats.price`, `reservations.expires_at`)
- [X] T057 [P] [US1] Crear `app/repositories/seats.py`:
  - Resuelve los asientos pedidos por zona, fila y número y los bloquea con `FOR UPDATE NOWAIT` en el orden de data-model.md `seats.id`.
  - Calcula la disponibilidad en el SQL, con `now()`, sobre `seats.status` y `seats.hold_expires_at`.
  - Marca los asientos `HELD` con `seats.reservation_id`.
  - Convierte el error 55P03 (bloqueo no disponible) en un error de dominio.
- [X] T058 [P] [US1] Crear `app/repositories/reservations.py`:
  - Inserta la reserva con `expires_at = now() + make_interval(secs => %s)` en el mismo `INSERT` (data-model.md `reservations.expires_at`, `reservations.created_at`, `reservations.status`) e inserta sus `reservation_seats`.
  - Verifica que el partido existe.
  - Vence en forma diferida la reserva activa ya vencida del propio aficionado (`reservations.expired_at`) y libera sus asientos.
- [X] T059 [P] [US1] Crear `app/repositories/tickets.py`: cuenta las entradas de un aficionado en un partido (data-model.md `tickets.user_id`, `tickets.match_id`)
- [X] T060 [US1] Crear `app/services/reservations.py`, con la constante `RESERVATION_TTL_SECONDS = 300` y `hold_seats()` (depende de T024 y de T056 a T059):
  - Una sola transacción con los pasos de research R9 en orden: idempotencia, vencimiento diferido de la reserva propia, tope de 4, bloqueo `NOWAIT` por `id`, disponibilidad, inserción y asientos `HELD`.
  - Convierte cada rechazo en su Problem Details: `seat-unavailable`, `not-found`, `active-reservation-exists` (también ante la violación del `UNIQUE` parcial) y `ticket-limit-exceeded`.
  - Guarda el recibo.
  - Emite las métricas `ReservationsCreated`, `SeatConflicts409` y `HoldLatencyMs`.
- [X] T061 [US1] Crear `app/routers/reservations.py` con `POST /v1/matches/{matchId}/reservations` (`require_fan`, `Idempotency-Key`, 201 con `Location`) y registrarlo en `app/main.py`
- [X] T062 [US1] Cerrar US1: regenerar `contracts/openapi.json` con `scripts/export_openapi.py`, pasar la puerta de calidad completa, revisar el cumplimiento con la constitución (en especial el Principio I) y registrar la fase en `ai/README.md`

**Punto de control**: US1 funciona y se prueba por sí sola; SC-001 pasa. Es el MVP.

---

## Fase 4: Historia 2 - Comprar los asientos apartados en pleno pico (P2)

**Objetivo**: confirmar la compra con 202, cobrar de forma asíncrona una sola vez, con reintentos
de 1, 2 y 4 s y DLQ, y dejar la compra confirmada, rechazada (la reserva sigue activa) o vencida
con reembolso.

**Prueba independiente**: con una reserva activa, dos confirmaciones dan una sola compra y un solo
cobro; al aprobarse, los asientos quedan `SOLD` y hay una entrada por asiento.

### Pruebas de la Historia 2 ⚠️

- [X] T063 [P] [US2] Agregar a `tests/support/flows.py` `purchase(client, sub, reservation_id, token, key=None)` y `process_payments()`, que ejecuta el relé hacia `payments-test` e invoca el handler del consumidor con cada mensaje hasta vaciar la cola
- [X] T064 [P] [US2] Crear `tests/unit/test_payment_gateway.py`:
  - Comportamiento de `tok_approve`, `tok_decline`, `tok_flaky` (falla 2 veces y aprueba), `tok_timeout` y `tok_slow`.
  - La misma clave devuelve la misma referencia y no cobra otra vez.
  - El reembolso es idempotente, y revertir un cobro inexistente no tiene efecto.
- [X] T065 [P] [US2] Crear `tests/contract/test_purchases_contract.py`: `POST /v1/reservations/{reservationId}/purchases` responde 202 con `Location` y el recibo del contrato, sin estado ni `payment_token`; responde 422 con un `payment_token` fuera de 3 a 64 caracteres, con campos desconocidos o sin `Idempotency-Key`
- [X] T066 [P] [US2] Crear `tests/integration/test_purchase_flow.py`:
  - Aprobado antes del vencimiento: compra y reserva `CONFIRMED`, una entrada por asiento y asientos `SOLD` sin `hold_expires_at`.
  - Rechazos inmediatos: reserva vencida, 409 `reservation-expired`; reserva confirmada, 409 `reservation-not-active`; reserva ajena, 403; rol `admin`, 403.
  - `tok_decline`: la compra queda `REJECTED` con motivo, la reserva sigue `ACTIVE` y otro aficionado recibe 409 por esos asientos.
  - Reintento con otra clave y `tok_approve` después del rechazo: compra y reserva `CONFIRMED`.
  - Rechazo y luego vencimiento: los asientos quedan disponibles.
  - Aprobado después del vencimiento: compra `EXPIRED`, sin entradas, y `refund_status` en `PENDING` que luego pasa a `REFUNDED`.
- [X] T067 [P] [US2] Crear `tests/integration/test_payments_consumer.py`:
  - El mismo mensaje procesado dos veces produce un solo efecto.
  - Una compra que ya no está `PENDING` termina con éxito, sin cambios.
  - Un mensaje inválido aparece en `batchItemFailures`.
  - `tok_flaky`: 2 reintentos y luego `CONFIRMED`, con el mismo `correlation_id` en los logs.
  - `tok_timeout`: se agotan los reintentos y el mensaje se reporta como fallido.
  - El paso de vencimiento de compras vence una compra `PENDING` cuya reserva venció, y emite el reembolso `UNCERTAIN_CHARGE` solo si `purchases.payment_attempted` es verdadero.
- [X] T068 [P] [US2] Crear `tests/concurrency/test_double_confirm.py` (marcador `concurrency`):
  - La misma clave, 10 veces en serie y 10 en paralelo, crea una sola compra y devuelve el mismo recibo.
  - Dos pestañas con claves distintas a la vez: una recibe 202 y la otra 409 `purchase-already-exists` con `purchase_url`.
  - Después de procesar todos los mensajes, duplicados incluidos, la pasarela registra como máximo un cobro y hay un solo juego de entradas (SC-002).

### Implementación de la Historia 2

- [X] T069 [P] [US2] Crear `app/integrations/payment_gateway.py`, la pasarela simulada de research R24, sin interfaz abstracta:
  - Es determinista según el token, y la referencia del cobro se deriva de la clave de idempotencia.
  - Lleva un registro en memoria de cobros y reembolsos por clave, para medir SC-002.
  - El retraso de `tok_slow` sale de `GATEWAY_SLOW_DELAY_SECONDS`.
- [X] T070 [P] [US2] Crear `app/schemas/purchases.py`: el pedido con `payment_token` de 3 a 64 caracteres (data-model.md `purchases.payment_token`; ningún modelo de respuesta lo incluye) y el recibo del contrato
- [X] T071 [P] [US2] Crear `app/repositories/purchases.py`:
  - Inserta la compra `PENDING` (data-model.md `purchases.reservation_id`, `purchases.user_id`, `purchases.amount`, `purchases.payment_token`, `purchases.status`, `purchases.created_at`). Si se viola el `UNIQUE` parcial, devuelve la compra existente.
  - Marca `purchases.payment_attempted`.
  - Finaliza la compra solo `WHERE status = 'PENDING'` (`purchases.status_reason`, `purchases.payment_reference`, `purchases.finalized_at`).
  - Maneja las transiciones de `purchases.refund_status`.
  - Busca las compras `PENDING` cuya reserva venció, en lotes, con `SKIP LOCKED`.
- [X] T072 [US2] Ampliar `app/repositories/reservations.py`, `app/repositories/seats.py` y `app/repositories/tickets.py` para confirmar una compra:
  - Bloquear la reserva con `FOR UPDATE` y marcarla `CONFIRMED` (data-model.md `reservations.confirmed_at`).
  - Pasar sus asientos a `SOLD` y limpiar `seats.hold_expires_at`.
  - Insertar las entradas (`tickets.match_id`, `tickets.seat_id`, `tickets.user_id`, `tickets.purchase_id`).
- [X] T073 [US2] Crear `app/services/purchases.py`:
  - `request_purchase()`, en una sola transacción:
    - Idempotencia y bloqueo de la reserva.
    - Dueño, o 403.
    - Rechazo con `reservation-expired` o `reservation-not-active` cuando corresponda.
    - Monto como suma de `reservation_seats.price`.
    - Compra `PENDING`, o 409 `purchase-already-exists` con `purchase_url`.
    - Outbox `purchase.requested` con el `correlation_id`.
    - Guarda el recibo.
  - `apply_payment_result()`, en una transacción con el orden de bloqueo reservas → compras → asientos → entradas:
    - Aprobado con la reserva vigente: `CONFIRMED`.
    - Aprobado con la reserva vencida: `EXPIRED`, reembolso `PENDING` y outbox `refund.requested` (`APPROVED_AFTER_EXPIRY`).
    - Rechazado: `REJECTED`, y la reserva sigue `ACTIVE`.
    - Si la compra ya no está `PENDING`, no cambia nada.
  - Emite las métricas de compras.
- [X] T074 [US2] Crear `app/services/payments.py`:
  - Procesa `purchase.requested` según contracts/queue-events.md: marca el intento y lee el token en una transacción corta; cobra fuera de toda transacción, con la clave `purchase_id` y con `retry.py`; y aplica el resultado.
  - Procesa `refund.requested`: reembolsa con la clave `refund:{purchase_id}` y deja `REFUNDED`.
  - Valida el sobre del mensaje.
  - Emite la métrica `PaymentLatencyMs`.
- [X] T075 [US2] Crear `app/handlers/payments_consumer.py`: handler SQS delgado que, por cada registro, fija el `correlation_id` desde el atributo, llama a `services/payments.py` y devuelve `{"batchItemFailures": [...]}` con los mensajes fallidos
- [X] T076 [P] [US2] Crear `scripts/local_sqs_poller.py`: sondeo largo sobre ElasticMQ que arma un evento con forma de SQS, invoca el mismo handler, borra los éxitos y deja visibles los fallidos (research R25)
- [X] T077 [US2] Comprobar que el servicio `payments-consumer` de `docker-compose.yml`, creado en Setup, arranca con `python scripts/local_sqs_poller.py` y procesa los mensajes de `payments`
- [X] T078 [US2] Agregar a la lista de `app/services/maintenance.py` el paso que vence las compras `PENDING` cuya reserva venció (FR-017), respetando el orden de bloqueo reserva → compra. Si `purchases.payment_attempted` es verdadero, emite `refund.requested` (`UNCERTAIN_CHARGE`).
- [X] T079 [US2] Crear `app/routers/purchases.py` con `POST /v1/reservations/{reservationId}/purchases` (`require_fan`, `Idempotency-Key`, 202 con `Location`) y registrarlo en `app/main.py`
- [X] T080 [US2] Cerrar US2: regenerar `contracts/openapi.json` con `scripts/export_openapi.py`, pasar la puerta de calidad completa, revisar el cumplimiento con la constitución (en especial el Principio III) y registrar la fase en `ai/README.md`

**Punto de control**: US1 y US2 funcionan; SC-002 pasa; `docker compose up` también levanta el
consumidor de pagos.

---

## Fase 5: Historia 3 - Consultar el estado de la compra en cualquier momento (P3)

**Objetivo**: el aficionado consulta sus reservas y compras con el estado proyectado según el
tiempo; el administrador consulta y lista todo, con filtros y paginación.

**Prueba independiente**: tras confirmar, el aficionado ve `PENDING` y luego el estado final;
otro aficionado recibe 403 y el administrador, 200.

### Pruebas de la Historia 3 ⚠️

- [X] T081 [P] [US3] Crear `tests/contract/test_status_contract.py`:
  - Los campos de `GET /v1/reservations/{id}` y de `GET /v1/purchases/{id}` siguen contracts/http-api.md e incluyen `server_time`.
  - `user_id` aparece solo para `admin`.
  - `payment_token` no aparece en ningún cuerpo de respuesta.
  - Los listados devuelven `{items, next_cursor}`.
- [X] T082 [P] [US3] Crear `tests/integration/test_status_queries.py`:
  - Una compra `PENDING` muestra los asientos, el monto y `reservation_expires_at`.
  - Los estados finales muestran `status_reason` y `refund_status`.
  - Una reserva vencida en la base, sin ticker, se ve `EXPIRED` y nunca `ACTIVE` (SC-004).
  - Una compra `PENDING` cuya reserva venció se ve `EXPIRED`.
  - La reserva lista sus compras, incluidas las rechazadas.
- [X] T083 [P] [US3] Crear `tests/integration/test_listings.py`:
  - Un aficionado con 25 compras y `limit` 10 recorre 3 páginas sin repetidos, ordenadas por `created_at DESC, id DESC`.
  - Ve solo sus compras, aunque envíe el `user_id` de otro.
  - El administrador filtra por `match_id`, `status` y `user_id`.
  - Un cursor alterado o un `limit` de 101 da 422.
- [X] T084 [P] [US3] Crear `tests/security/test_ownership.py` (SC-010):
  - Una reserva o compra ajena da 403 `forbidden`, sin identificadores ni datos del recurso.
  - Una inexistente da 404.
  - El administrador recibe 200.
  - Todos los `GET` responden 401 sin token.

### Implementación de la Historia 3

- [X] T085 [P] [US3] Agregar a `app/schemas/reservations.py` y a `app/schemas/purchases.py` los modelos de estado y de página del contrato, con `user_id` opcional (solo para `admin`) y sin `payment_token`
- [X] T086 [P] [US3] Agregar a `app/repositories/reservations.py`:
  - La lectura por `id` con el estado proyectado en el SQL: `ACTIVE` con `expires_at <= now()` se devuelve `EXPIRED` (data-model.md `reservations.status`). Incluye `now()` como `server_time`, los asientos y las compras.
  - El listado por cursor con filtros, sobre los índices de data-model.md.
- [X] T087 [P] [US3] Agregar a `app/repositories/purchases.py`:
  - La lectura por `id` con el estado proyectado: `PENDING` con la reserva vencida se devuelve `EXPIRED` (data-model.md `purchases.status`). Incluye `server_time`.
  - El listado por cursor del aficionado y el del administrador (por partido, uniendo con `reservations`).
- [X] T088 [US3] Agregar a `app/services/reservations.py` la consulta (404 si no existe; `ensure_owner_or_admin`) y el listado (para el rol `fan`, el `user_id` se fija en el `sub`)
- [X] T089 [P] [US3] Agregar a `app/services/purchases.py` la consulta y el listado de compras, con las mismas reglas de dueño y administrador
- [X] T090 [US3] Agregar a `app/routers/reservations.py` `GET /v1/reservations/{reservationId}` y `GET /v1/reservations`
- [X] T091 [P] [US3] Agregar a `app/routers/purchases.py` `GET /v1/purchases/{purchaseId}` y `GET /v1/purchases`
- [X] T092 [US3] Cerrar US3: regenerar `contracts/openapi.json` con `scripts/export_openapi.py`, pasar la puerta de calidad completa, revisar el cumplimiento con la constitución (en especial el Principio V: 401 frente a 403 y acceso del dueño) y registrar la fase en `ai/README.md`

**Punto de control**: US1 a US3 funcionan; SC-004 y SC-010 pasan.

---

## Fase 6: Historia 4 - Liberación automática de reservas vencidas (P4)

**Objetivo**: las reservas que no se pagan vencen a los 5 minutos y sus asientos vuelven a estar
disponibles al instante, aunque el ticker se atrase o se detenga; el ticker solo persiste el
estado.

**Prueba independiente**: con el ticker detenido y una reserva vencida en la base, otro aficionado
aparta los mismos asientos y la consulta da `EXPIRED`; al correr el paso de vencimiento, el estado
queda persistido.

### Pruebas de la Historia 4 ⚠️

- [X] T093 [P] [US4] Crear `tests/integration/test_expiry_without_ticker.py`, sin ticker y con `expires_at` movido a `now()` en la base:
  - Otro aficionado aparta esos asientos en la misma prueba, dentro del primer segundo (SC-003).
  - La consulta da `EXPIRED`.
  - Comprar da 409 `reservation-expired`.
- [X] T094 [P] [US4] Crear `tests/integration/test_expiry_step.py`:
  - El paso deja la reserva `EXPIRED` con `reservations.expired_at`, y sus asientos `AVAILABLE`, sin `seats.reservation_id` ni `seats.hold_expires_at`.
  - Correr el paso dos veces da el mismo resultado.
  - Una reserva `CONFIRMED` nunca vence y sus asientos siguen `SOLD`.
  - El paso no toca un asiento que otro aficionado ya volvió a apartar.
- [X] T095 [P] [US4] Crear `tests/concurrency/test_expiry_parallel.py` (marcador `concurrency`): dos ejecuciones simultáneas del paso sobre 200 reservas vencidas, mientras otros aficionados apartan esos asientos, terminan sin errores, sin asientos con dos dueños y con cada reserva procesada una vez (FR-025)

### Implementación de la Historia 4

- [X] T096 [US4] Agregar a `app/repositories/reservations.py` y a `app/repositories/seats.py` el vencimiento en lotes:
  - Toma con `SKIP LOCKED` las reservas `ACTIVE` con `expires_at <= now()` y las marca `EXPIRED` (data-model.md `reservations.expired_at`).
  - Libera solo los asientos `HELD` cuyo `seats.reservation_id` es el de esa reserva.
- [X] T097 [US4] Agregar a la lista de `app/services/maintenance.py` el paso de vencimiento de reservas, antes del de compras, con la métrica `ReservationsExpired`
- [X] T098 [US4] Cerrar US4: regenerar `contracts/openapi.json` con `scripts/export_openapi.py`, pasar la puerta de calidad completa, revisar el cumplimiento con la constitución (en especial el Principio II: la corrección no depende del ticker) y registrar la fase en `ai/README.md`

**Punto de control**: las cuatro funcionalidades obligatorias funcionan sin la sala; SC-003 pasa.

---

## Fase 7: Historia 5 - Sala de espera virtual (P5)

**Objetivo**: solo N aficionados (1 000 por defecto, configurable por partido) pueden apartar a
la vez; los demás esperan por orden de llegada, consultan su posición y entran cuando se libera un
lugar. El acceso se exige en el servicio de reservas.

**Prueba independiente**: con capacidad 2, tres aficionados ingresan: dos quedan admitidos y el
tercero espera en la posición 1 sin poder apartar; cuando termina un turno, el tercero queda
admitido y aparta.

### Pruebas de la Historia 5 ⚠️

- [X] T099 [P] [US5] Crear `tests/support/waiting_room.py` con `admit_fan(match_id, sub)` y `admit_fans(match_id, subs)`. Crean la sala si falta, con capacidad suficiente, hacen ingresar a cada aficionado con `services/waiting_room.py` y corren un ciclo de admisión: el mismo camino que en producción.
- [X] T100 [P] [US5] Crear `tests/unit/test_waiting_room_policy.py`:
  - Posición = `max(1, queue_number − admitted_watermark)` (data-model.md `turns.queue_number`, `waiting_rooms.admitted_watermark`).
  - `Retry-After` de 3, 15 y 60 s según los cortes de la configuración.
  - Proyección del turno: acceso vencido sin reserva → `ENDED` con `ACCESS_EXPIRED`; reserva confirmada → `PURCHASED`; reserva vencida → `RESERVATION_EXPIRED`.
- [X] T101 [P] [US5] Crear `tests/contract/test_turns_contract.py`:
  - `POST /v1/matches/{matchId}/turns` responde 201 o 200 con `Location`, `Retry-After` y el recibo, sin estado.
  - Campos del `GET` del turno.
  - El `GET` del administrador incluye `summary` e `items`.
  - El 403 `waiting-room-access-required` incluye `turn_state`, `position` y `turn_url`.
- [X] T102 [P] [US5] Crear `tests/integration/test_waiting_room_flow.py`:
  - Admisión y espera:
    - La prueba independiente con capacidad 2.
    - El orden de llegada se respeta con 10 aficionados y capacidad 3 a lo largo de varios ciclos (SC-014).
    - La posición nunca aumenta.
  - Fin del turno:
    - Termina al confirmarse la compra (`PURCHASED`) o al vencer la reserva (`RESERVATION_EXPIRED`); un pago rechazado no lo termina.
    - Un aficionado con el turno terminado puede volver a ingresar con otra clave y recibe un `queue_number` mayor.
  - Permisos y límites:
    - `admin` no ingresa (403).
    - Con 4 entradas, ingresar da 409 `ticket-limit-reached`.
    - Consultar el turno de otro aficionado da 403.
  - El resumen del administrador cuenta los turnos en espera y los admitidos.
  - Ingresar no cambia ningún asiento.
- [X] T103 [P] [US5] Crear `tests/concurrency/test_waiting_room_capacity.py` (marcador `concurrency`):
  - Con capacidad N = 50, 200 ingresos simultáneos (M) y un ciclo, quedan en la base exactamente N accesos vigentes y M − N turnos en espera.
  - Con 4 ciclos de admisión en paralelo mientras otros hilos terminan turnos (vencen accesos y confirman compras), un muestreo cada 50 ms nunca ve más de N accesos vigentes (SC-013).
  - El mismo aficionado ingresa 20 veces en paralelo con claves distintas: queda un solo turno y todas las respuestas apuntan a él.
- [X] T104 [P] [US5] Crear `tests/integration/test_access_enforcement.py`:
  - Apartar sin turno, en espera, con `access_expires_at` en el pasado (sin ticker) o con el turno terminado (compra confirmada o reserva vencida) da 403 `waiting-room-access-required` con el estado del turno, sin crear la reserva ni cambiar asientos.
  - Con una reserva activa y el acceso vigente, otro apartado da 409 `active-reservation-exists`; con el acceso ya vencido, 403 `waiting-room-access-required` con `reservation_url`. En ningún caso se crea otra reserva.
  - Un apartado rechazado (409) dentro del plazo no termina el turno, y el reintento funciona.
  - Vencer el acceso después de apartar no cambia `reservations.expires_at` ni `reservations.status`, y comprar sigue permitido sin turno.
- [X] T105 [P] [US5] Crear `tests/integration/test_waiting_room_config.py`:
  - Subir `waiting_rooms.capacity` de 2 a 5 con un `UPDATE` hace que el siguiente ciclo admita hasta 5, sin reiniciar.
  - Bajar `waiting_rooms.access_ttl_seconds` a 30 da `access_expires_at − admitted_at` = 30 s en las admisiones nuevas.
  - Una sala creada sin valores toma `WAITING_ROOM_DEFAULT_CAPACITY` y `WAITING_ROOM_ACCESS_TTL_SECONDS`.
  - Cambiar los cortes `POLL_*` cambia `Retry-After`.
- [X] T106 [US5] Adaptar las pruebas que apartan para que admitan antes al aficionado con `tests/support/waiting_room.py`:
  - Archivos: `tests/integration/test_hold_seats.py`, `tests/integration/test_hold_limits.py`, `tests/integration/test_hold_idempotency.py`, `tests/contract/test_reservations_contract.py`, `tests/integration/test_purchase_flow.py`, `tests/concurrency/test_double_confirm.py`, `tests/integration/test_payments_consumer.py` y `tests/concurrency/test_same_seat.py` (admite a los 1 000 aficionados con capacidad 1 000).
  - `hold()` de `tests/support/flows.py` admite primero, lo que cubre las pruebas de US3 y US4.
  - En `test_hold_limits.py`, la segunda reserva sigue esperando 409 `active-reservation-exists`, porque ocurre con el acceso vigente; apartar otra vez tras una reserva vencida vuelve a ingresar antes a la sala.
  - `tests/security/test_hold_security.py` sigue esperando 403 `forbidden` para `admin`.

### Implementación de la Historia 5

- [X] T107 [US5] Crear `migrations/20261211000005_waiting_room.sql` con:
  - La secuencia `turn_queue_number_seq`.
  - La tabla `waiting_rooms` (data-model.md `waiting_rooms.match_id`, `waiting_rooms.capacity`, `waiting_rooms.access_ttl_seconds`, `waiting_rooms.admitted_watermark`, `waiting_rooms.updated_at`).
  - La tabla `turns` (`turns.id`, `turns.match_id`, `turns.user_id`, `turns.queue_number`, `turns.state`, `turns.joined_at`, `turns.admitted_at`, `turns.access_expires_at`, `turns.reservation_id`, `turns.ended_at`, `turns.ended_reason`), con los `CHECK` de coherencia por estado, el `UNIQUE` parcial de turno vigente y los índices parciales de data-model.md.
- [X] T108 [US5] Agregar a `seed/seed.sql` la sala del partido de prueba, con las variables de `psql` `:room_capacity` y `:access_ttl`, y pasarlas desde `WAITING_ROOM_DEFAULT_CAPACITY` y `WAITING_ROOM_ACCESS_TTL_SECONDS` en el servicio `migrate` de `docker-compose.yml`
- [X] T109 [P] [US5] Crear `app/repositories/waiting_rooms.py`: crear una sala con los valores por defecto de `Settings`; leerla sin bloquear; bloquearla `FOR UPDATE` para el ciclo de admisión; avanzar `waiting_rooms.admitted_watermark`; y contar los turnos en espera y los admitidos para el resumen
- [X] T110 [P] [US5] Crear `app/repositories/turns.py`:
  - Busca el turno vigente por `(match_id, user_id)`, lo inserta (`turns.queue_number` desde la secuencia) y lo lee por `id`.
  - Termina en forma condicional, con `now()`, los turnos cuya ocupación acabó, con los motivos de `turns.ended_reason`.
  - Cuenta los admitidos y admite a los primeros en espera por `queue_number`, con `turns.access_expires_at = now() + ttl` en la misma sentencia.
  - Bloquea el turno vigente para apartar y vincula `turns.reservation_id`.
  - Lista los turnos por `queue_number` para el administrador.
- [X] T111 [P] [US5] Crear `app/schemas/turns.py` según contracts/http-api.md: el recibo, el estado del turno (`state`, `position`, `access_expires_at`, `reservation_url`, `ended_reason`, `retry_after_seconds` y `server_time`), el resumen de la sala y la página del administrador
- [X] T112 [US5] Crear `app/services/waiting_room.py`:
  - Posición, `Retry-After` según la configuración y proyección del estado del turno.
  - `join()`, con el algoritmo de research R6:
    - Idempotencia y fin diferido del turno propio.
    - Si hay un turno vigente, responde 200.
    - Con 4 entradas, responde 409 `ticket-limit-reached`.
    - Inserta el turno; si choca con el `UNIQUE` parcial, relee el turno y responde 200.
  - `get_turn()`, solo para el dueño, y `list_turns()`, para el administrador.
  - `verify_access_for_hold()`: bloquea el turno vigente y exige que siga `ADMITTED` según la proyección (no terminado por una compra confirmada ni por una reserva vencida) y `access_expires_at > now()`; si no, lanza 403 `waiting-room-access-required` con `turn_state`, `position`, `turn_url` y, si tiene una reserva activa, `reservation_url`.
  - Ninguna función escribe en `reservations` ni bloquea filas de asientos o de reservas, y ninguna respuesta afirma ni insinúa que el aficionado tiene entradas aseguradas (Principio IX).
- [X] T113 [US5] Agregar a `app/services/waiting_room.py` `run_admission_cycle(match_id)`, según research R4:
  - En una sola transacción: bloquea la sala, termina los turnos cuya ocupación acabó, cuenta los admitidos, admite `capacity − ocupados` por orden de llegada (sin `SKIP LOCKED`) y avanza la marca. Lee `reservations` sin bloquearlas (Principio IX).
  - Emite las métricas `AdmissionsPerCycle`, `TurnsAdmitted`, `TurnsWaiting`, `RoomCapacity`, `TurnsEnded` (por motivo), `AccessExpiredUnused`, `WaitTimeSeconds`, `AdmissionCycleDurationMs` y `AdmissionLastSuccessAge`.
- [X] T114 [US5] Crear `app/routers/turns.py` y registrarlo en `app/main.py`, con:
  - `POST /v1/matches/{matchId}/turns`: `require_fan` e `Idempotency-Key`; responde 201 o 200 con `Location` y `Retry-After`.
  - `GET /v1/matches/{matchId}/turns/{turnId}`: solo el dueño; `Retry-After` solo en `WAITING`.
  - `GET /v1/matches/{matchId}/turns`: `require_admin`.
- [X] T115 [US5] Agregar `run_admission_cycle` de cada sala como primer paso de la lista de `app/services/maintenance.py`
- [X] T116 [US5] Exigir el acceso en `app/services/reservations.py`, dentro de la transacción de apartar y antes de bloquear asientos:
  - Llamar a `verify_access_for_hold()` como segundo paso de research R9, sin excepciones: sin acceso vigente, 403 aunque el aficionado tenga una reserva activa (Principios V y IX).
  - Con el acceso vigente, las reglas de FR-006 siguen igual; por ejemplo, 409 `active-reservation-exists` si ya tiene una reserva activa.
  - Después de insertar la reserva, vincularla al turno.
  - Emitir la métrica `AccessDenied403`.
  - La reserva no guarda ninguna referencia al turno (Principio IX).
- [X] T117 [US5] Cerrar US5: regenerar `contracts/openapi.json` con `scripts/export_openapi.py`, pasar la puerta de calidad completa, revisar el cumplimiento con la constitución (en especial el Principio IX: acceso validado en `services/` dentro de la transacción de apartar, y la sala sin escribir en `reservations`) y registrar la fase en `ai/README.md`

**Punto de control**: las cinco historias funcionan; todas las pruebas de la sala del
Principio VIII pasan, incluidas las de US1 a US4 adaptadas.

---

## Fase 8: Polish y aspectos transversales

**Propósito**: entregables del caso, carga, resiliencia, infraestructura en AWS, documentación,
evidencia de IA, frontend y puerta de calidad.

### Contrato, colección y demos

- [X] T118 Agregar a `tests/contract/test_openapi_snapshot.py` la verificación de que `contracts/openapi.json` incluye todas las rutas y los códigos de contracts/http-api.md, con `Location` en las respuestas 201 y 202 y las respuestas de error como Problem Details (Principio IV)
- [X] T119 [P] Crear `api.http` con variables de URL y tokens, y todas las peticiones del contrato en el orden de los escenarios de quickstart.md, incluidas la repetición con la misma clave y los casos de error
- [X] T120 [P] Crear `scripts/demo_flow.py`: recorre ingreso, admisión, apartado, pago rechazado, pago aprobado y consulta contra la API de compose, mostrando cada respuesta
- [X] T121 [P] Crear `scripts/demo_contention.py`: lanza 1 000 apartados simultáneos del mismo asiento, con aficionados ya admitidos, e imprime 1 éxito, 999 respuestas 409 y el dueño en la base
- [X] T122 [P] Crear `scripts/demo_waiting_room.py`: baja la capacidad a 1, hace ingresar a varios aficionados y muestra las posiciones, la admisión cuando se libera el lugar y el 403 de quien espera

### Carga y resiliencia

- [X] T123 [P] Crear `tests/load/locustfile.py` con los dos perfiles de research R20:
  - Perfil A (sala): 20 000 usuarios en 60 s que respetan `Retry-After`, con capacidad 100.
  - Perfil B (compra): los admitidos apartan con un 30 % de contención y compran con `tok_approve`, `tok_decline` y `tok_flaky`.
- [X] T124 [P] Crear `scripts/check_invariants.py`:
  - Durante la carga, muestrea cada 100 ms el máximo de accesos vigentes.
  - Al final verifica que ningún asiento tenga dos entradas, que los admitidos nunca superen la capacidad y que no quede ninguna compra `PENDING` con la reserva vencida.
- [X] T125 Agregar a `docker-compose.yml` el servicio `locust` en el perfil `load`, con una imagen que instale el grupo `load` de uv, `tests/load/locustfile.py` y la interfaz en el puerto 8089
- [X] T126 [P] Crear `tests/resilience/test_dlq_redrive.py` (marcador `resilience`): con `tok_timeout`, el mensaje llega a `payments-test-dlq` tras 3 recepciones; reenviarlo a la cola principal no duplica cobros ni reembolsos
- [X] T127 [P] Crear `tests/resilience/test_degraded_dependencies.py` (marcador `resilience`):
  - Con el relé detenido, las compras siguen `PENDING` y el atraso del outbox crece; al reanudarlo, se publican y terminan.
  - Con la base inaccesible, el health y la API responden 503 `service-unavailable`, y la API incluye `Retry-After`.
  - Un reembolso que agota los reintentos queda `PENDING` y visible.
  - Con `tok_slow`, la compra vence y termina `REFUNDED`.

### Infraestructura en AWS

- [X] T128 Crear `template.yaml` (AWS SAM) con:
  - REST API con X-Ray, CORS, throttling de etapa (8 000/4 000) y throttling por ruta según research R21.
  - Función de la API: Mangum, arm64, 1 024 MB, timeout de 10 s, concurrencia reservada 400 y concurrencia aprovisionada como parámetro.
  - Función del ticker: EventBridge `rate(1 minute)` sin reintentos, concurrencia reservada 1 y timeout de 70 s.
  - Función del consumidor: SQS con `BatchSize` 1, `MaximumConcurrency` 30, `ReportBatchItemFailures` y timeout de 30 s.
  - Colas: `payments` (180 s y `maxReceiveCount` 3) y `payments-dlq` (14 días).
  - Variables de entorno de capacidad, vigencia del acceso e intervalos de consulta de la sala.
  - VPC, RDS Proxy y Secrets Manager como parámetros.
- [X] T129 Agregar a `template.yaml`:
  - El WebACL de AWS WAF (300 peticiones cada 5 minutos por `Authorization` y 2 000 por IP), asociado a la etapa.
  - Las respuestas de API Gateway 429, 403 y 5xx como Problem Details, con `Retry-After` en la 429.
  - Las alarmas de research R18: DLQ con mensajes, admisión detenida (con matemática de métricas y `AdmissionLastSuccessAge`), `OutboxOldestAgeSeconds` mayor que 30 s y errores 5xx por encima del 1 %.
- [X] T130 [P] Crear `scripts/check_throttling.py`, para una etapa desplegada en AWS (no corre en local): lanza una ráfaga por encima del límite de una ruta y comprueba que el exceso recibe en menos de 1 s un 429 Problem Details con `Retry-After`, y que las peticiones aceptadas responden normalmente (SC-009)

### Documentación y evidencia

- [X] T131 [P] Crear `tests/unit/test_architecture.py` (Principio VII): ningún `fastapi` en `app/services/` ni en `app/repositories/`; `psycopg` solo en `app/db.py` y `app/repositories/`; ningún SQL fuera de `app/repositories/`
- [X] T132 [P] Crear `docs/architecture.md` con los diagramas de arquitectura, de entidades y relaciones y de secuencia, y el orden de bloqueo, tomados de plan.md y data-model.md
- [X] T133 Crear `README.md` con:
  - Cómo levantar todo con un comando.
  - Los supuestos.
  - Las decisiones, con las alternativas descartadas (research.md).
  - El análisis de capacidad de research R21, completado con los resultados de T123 a T125.
  - Las desviaciones de Complexity Tracking: el WAF (y su ausencia en local) y la cancelación de reservas, fuera de alcance (Principio II).
  - Qué quedó fuera.
  - Cómo probar, incluida la colección `api.http`, y cómo se verifica SC-009 con `scripts/check_throttling.py`.
- [X] T134 [P] Completar `ai/README.md`, creado en Setup, con los seis puntos de la constitución:
  1. Enfoque y fases de Spec Kit.
  2. Herramientas y modelos.
  3. Artefactos (`CLAUDE.md`, prompts clave).
  4. Al menos 3 propuestas de la IA corregidas o rechazadas, y cómo se verificaron.
  5. Tokens y costo aproximados.
  6. Qué no se delegó.

### Frontend Angular mínimo (opcional según la constitución)

- [ ] T135 Crear el frontend Angular mínimo en `frontend/`, con componentes independientes y rutas, y `proxy.conf.json` hacia `http://localhost:8000`:
  - `src/app/core/api.service.ts`: agrega el encabezado `Authorization`, genera una `Idempotency-Key` por acción del usuario y la reutiliza en los reintentos, y lee los Problem Details.
  - `src/app/core/session.service.ts`: el usuario pega el JWT emitido por `scripts/issue_token.py`; el rol solo decide qué se muestra.
  - `src/app/core/server-clock.ts`: calcula el desfase respecto de `server_time`.
- [ ] T136 [P] Crear `frontend/src/app/pages/waiting-room/`: ingresar a la sala, consultar respetando `Retry-After`, y mostrar el estado, la posición y el plazo para apartar, sin insinuar que hay entradas aseguradas (Principio IX)
- [ ] T137 [P] Crear `frontend/src/app/pages/hold/`: formulario de 1 a 4 asientos por zona, fila y número, y mensajes con el motivo y el siguiente paso de cada 403, 404, 409 y 422
- [ ] T138 [P] Crear `frontend/src/app/pages/reservation/`: cuenta regresiva con el reloj del servidor, confirmación con un selector de token simulado y consulta de la compra hasta su estado final, con `refund_status`
- [ ] T139 [P] Crear `frontend/src/app/pages/admin/`: resumen de la sala y listados de reservas y compras con filtros
- [ ] T140 Agregar a `docker-compose.yml` el servicio `frontend` en el perfil `frontend` (puerto 4200; `CORS_ALLOWED_ORIGINS=http://localhost:4200` ya está en `.env.example` y en compose) y la sección del frontend a `README.md`

### Cierre

- [X] T141 Cerrar Polish: puerta de calidad completa (`ruff check`, `ruff format --check`, `mypy --strict app`, `pytest -m "not load"`, `pip-audit`, la prueba del contrato OpenAPI y `sam validate --lint`), corregir lo que falle, revisar el cumplimiento con la constitución y registrar los hallazgos en `ai/README.md`
- [X] T142 Recorrer `specs/001-venta-entradas-mundial/quickstart.md` completo (secciones 1 a 8) y registrar los resultados en `README.md` y en `ai/README.md`

---

## Dependencias y orden de ejecución

### Dependencias entre fases

- **Setup (fase 1)**: no depende de nada.
- **Foundational (fase 2)**: depende de Setup y bloquea todas las historias.
- **Historias (fases 3 a 7)**: dependen de Foundational. Siguen el orden de prioridad, porque
  forman un recorrido (ver abajo).
- **Polish (fase 8)**: depende de las historias que se vayan a entregar. T118 necesita todas las
  rutas; T133 necesita los resultados de carga (T123 a T125).

### Dependencias entre historias

| Historia | Depende de | Por qué |
|---|---|---|
| US1 | Foundational | Es la base del recorrido |
| US2 | US1 | Una compra exige una reserva; las pruebas apartan con el endpoint de US1 |
| US3 | US1 y US2 | Consulta reservas (US1) y compras (US2) |
| US4 | US1 (y US2 para T094) | La prueba "una reserva confirmada no vence" necesita la compra |
| US5 | US1 a US4 | Exige el acceso al apartar (US1); el turno termina con la compra (US2) o el vencimiento; adapta las pruebas de US1 a US4 |

Con más de una persona, tras US1 se pueden hacer US2 y US4 en paralelo; US3 va después de US2,
y US5 al final.

### Dentro de Foundational

T011–T015 → T016. T017–T019 → T020–T023 → T024 y T025 → T026 → T027 → T028.
T029, T030 y T031 → T032 → T033 → T034 → T035. T036 necesita T016 y T026. T037–T039 en paralelo.
T040–T047 al final de la fase; T048 la cierra.

### Dentro de cada historia

- Las pruebas se escriben y fallan antes de implementar.
- Esquemas y repositorios, luego servicios, luego routers y handlers.
- Cada fase termina con su tarea de cierre (puerta de calidad, `contracts/openapi.json` regenerado,
  revisión de cumplimiento y registro en `ai/README.md`) antes de pasar a la siguiente.

### Oportunidades de paralelismo

- Setup: T004, T005, T006, T008 y T009.
- Foundational: las cuatro migraciones y el seed (T011–T015); el núcleo en dos grupos (T017–T019
  y T020–T023); T029, T030 y T031; las ayudas de pruebas (T037–T039); y las pruebas de la base
  (T040–T047).
- Cada historia: todas sus pruebas [P] juntas, y sus esquemas y repositorios [P] juntos.
- Polish: colección y demos (T119–T122); carga y resiliencia (T123, T124, T126 y T127); la ráfaga
  de throttling (T130); documentación (T131, T132 y T134); y las páginas del frontend (T136–T139).

---

## Ejemplos de paralelismo

### Historia 1

```text
# Pruebas, juntas:
Tarea: "T050 Contrato de POST reservations en tests/contract/test_reservations_contract.py"
Tarea: "T051 Apartado, todo o nada y disponibilidad por tiempo en tests/integration/test_hold_seats.py"
Tarea: "T052 Límites de FR-006 en tests/integration/test_hold_limits.py"
Tarea: "T053 Idempotencia del apartado en tests/integration/test_hold_idempotency.py"
Tarea: "T054 SC-001 con 1 000 solicitudes en tests/concurrency/test_same_seat.py"
Tarea: "T055 401 y 403 en tests/security/test_hold_security.py"

# Esquemas y repositorios, juntos:
Tarea: "T056 app/schemas/reservations.py"
Tarea: "T057 app/repositories/seats.py"
Tarea: "T058 app/repositories/reservations.py"
Tarea: "T059 app/repositories/tickets.py"
```

### Historia 2

```text
Tarea: "T064 tests/unit/test_payment_gateway.py"
Tarea: "T065 tests/contract/test_purchases_contract.py"
Tarea: "T066 tests/integration/test_purchase_flow.py"
Tarea: "T067 tests/integration/test_payments_consumer.py"
Tarea: "T068 tests/concurrency/test_double_confirm.py"

Tarea: "T069 app/integrations/payment_gateway.py"
Tarea: "T070 app/schemas/purchases.py"
Tarea: "T071 app/repositories/purchases.py"
```

### Historia 3

```text
Tarea: "T081 tests/contract/test_status_contract.py"
Tarea: "T082 tests/integration/test_status_queries.py"
Tarea: "T083 tests/integration/test_listings.py"
Tarea: "T084 tests/security/test_ownership.py"

Tarea: "T085 esquemas de estado en app/schemas/"
Tarea: "T086 lecturas en app/repositories/reservations.py"
Tarea: "T087 lecturas en app/repositories/purchases.py"
```

### Historia 4

```text
Tarea: "T093 tests/integration/test_expiry_without_ticker.py"
Tarea: "T094 tests/integration/test_expiry_step.py"
Tarea: "T095 tests/concurrency/test_expiry_parallel.py"
```

### Historia 5

```text
Tarea: "T100 tests/unit/test_waiting_room_policy.py"
Tarea: "T101 tests/contract/test_turns_contract.py"
Tarea: "T102 tests/integration/test_waiting_room_flow.py"
Tarea: "T103 tests/concurrency/test_waiting_room_capacity.py"
Tarea: "T104 tests/integration/test_access_enforcement.py"
Tarea: "T105 tests/integration/test_waiting_room_config.py"

Tarea: "T109 app/repositories/waiting_rooms.py"
Tarea: "T110 app/repositories/turns.py"
Tarea: "T111 app/schemas/turns.py"
```

---

## Estrategia de implementación

### Primero el MVP (solo la Historia 1)

1. Fase 1: Setup.
2. Fase 2: Foundational (bloquea todo lo demás).
3. Fase 3: Historia 1.
4. **Parar y validar**: SC-001 (1 000 solicitudes por el mismo asiento, 1 éxito), todo o nada,
   límite de 4 e idempotencia del apartado.

### Entrega incremental

1. Setup y Foundational: la base, con el ticker y el relé del outbox funcionando.
2. US1 (MVP): apartar sin sobreventa.
3. US2: comprar con un solo cobro, reintentos y DLQ.
4. US3: consultar el estado en cualquier momento.
5. US4: liberación automática con el ticker detenido o atrasado.
6. US5: sala de espera; exige el acceso al apartar y adapta las pruebas anteriores.
7. Polish: entregables, carga, SAM, documentación, `/ai` y frontend.

### Si el plazo de un día no alcanza

Se recorta en este orden: primero el frontend (T135–T140, opcional según la constitución) y
después los scripts de demo (T120–T122). No se recortan las pruebas del Principio VIII, la
plantilla SAM, el README con el análisis de capacidad, `contracts/openapi.json`, la colección
`api.http` ni `/ai`, porque son entregables obligatorios. Lo que no se haga se declara en el
README.

---

## Notas

- **Commits**: según la constitución, al menos un commit por fase de `tasks.md` (Setup,
  Foundational, cada historia y Polish), con Conventional Commits y el rango de tareas, por
  ejemplo `feat(us1): apartar asientos [T049-T062]`. Antes de cada uno debe pasar la puerta de
  calidad. Los commits los hace el autor; este documento no hizo ninguno.
- **Tareas de cierre**: cada fase termina con una tarea que aplica la puerta de calidad, regenera
  `contracts/openapi.json`, revisa el cumplimiento con la constitución y registra la fase en
  `ai/README.md`, como exige la constitución al cerrar cada fase.
- **Pendiente en la spec: agotamiento de entradas.** La spec no define qué pasa con la sala cuando
  se venden los 40 000 asientos (plan.md, Hallazgos 1), así que no hay tareas para eso. Si se
  resuelve con `/speckit-clarify`, hay que agregar las tareas a US5.
- **Frontend**: plan.md lo incluye como opcional desde el análisis ([analysis.md](./analysis.md)).
  La API se puede usar completa sin él.
- **Decisiones del plan que la spec todavía no recoge** (respuesta 409 a la segunda pestaña,
  recibos inmutables, un usuario con dos roles tratado como administrador, 403 por falta de
  acceso, entre otras; ver plan.md, Hallazgos 2): las tareas las implementan tal como están en
  los contratos.
- [P] = archivos distintos y sin dependencias pendientes dentro de su sección; [USn] = trazabilidad
  hacia la historia.
