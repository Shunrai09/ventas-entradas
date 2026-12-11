# Ventas-Entradas

Backend para vender las entradas de un partido del Mundial: 40 000 asientos y 200 000 aficionados
en los primeros 10 minutos, con una sala de espera virtual, reservas temporales de 5 minutos y
compra asíncrona. Es un caso técnico con plazo de un día. Todo el proyecto (documentación, mensajes
de error y comentarios) se escribe en **español**.

## La constitución manda

[.specify/memory/constitution.md](.specify/memory/constitution.md) (v1.1.0) prevalece sobre
cualquier otra guía, incluida esta. Antes de diseñar o implementar, respeta sus nueve principios:

- I. Cero sobreventa (no negociable).
- II. Reserva de 300 s.
- III. Idempotencia y resiliencia.
- IV. Contrato primero.
- V. Seguridad.
- VI. Observabilidad.
- VII. Capas y simplicidad.
- VIII. Pruebas de invariantes.
- IX. Sala de espera virtual.

Cualquier desviación se justifica en la sección Complexity Tracking del plan.

## Funcionalidad activa

`specs/001-venta-entradas-mundial/` (la ruta está en `.specify/feature.json`). La rama de git es
`001-ticket-holds-purchase`.

| Artefacto | Contenido |
|---|---|
| [spec.md](specs/001-venta-entradas-mundial/spec.md) | Historias US1 a US5, FR-001 a FR-037, SC-001 a SC-016 |
| [plan.md](specs/001-venta-entradas-mundial/plan.md) | Arquitectura, Constitution Check, Complexity Tracking, estructura |
| [research.md](specs/001-venta-entradas-mundial/research.md) | Decisiones R1 a R26 con alternativas descartadas y el análisis de capacidad (R21) |
| [data-model.md](specs/001-venta-entradas-mundial/data-model.md) | Diagrama ER, máquinas de estado, restricciones, índices y orden de bloqueo |
| [contracts/http-api.md](specs/001-venta-entradas-mundial/contracts/http-api.md) | API REST v1 y catálogo de Problem Details |
| [contracts/queue-events.md](specs/001-venta-entradas-mundial/contracts/queue-events.md) | Eventos de SQS (`purchase.requested`, `refund.requested`) |
| [quickstart.md](specs/001-venta-entradas-mundial/quickstart.md) | Cómo levantar y validar de punta a punta |
| [checklists/](specs/001-venta-entradas-mundial/checklists/) | Calidad de la spec y de los requisitos de concurrencia y seguridad |

## Stack

- **Aplicación**: Python 3.12, FastAPI, Pydantic v2 y pydantic-settings, Mangum.
- **Base de datos**: psycopg 3 con psycopg_pool y SQL parametrizado, sin ORM. PostgreSQL 15+
  (16 en local) detrás de RDS Proxy. Migraciones SQL con dbmate.
- **AWS**: Lambda (arm64) y API Gateway REST con AWS SAM; SQS `payments` con DLQ; AWS WAF.
  Powertools para logs, métricas EMF y trazas.
- **Local**: `docker compose` con ElasticMQ como SQS. PostgreSQL en `localhost:5433`, SQS en
  `localhost:9324` y su interfaz en `localhost:9325`.
- **Autenticación**: JWT RS256 con PyJWT. En AWS, Cognito; en local, un emisor simulado.
- **Herramientas**: uv con tres grupos en `backend/pyproject.toml`: `server` (uvicorn), `dev`
  (pytest con httpx, ruff con la regla S608 y líneas de 100, `mypy --strict`, pip-audit y cfn-lint) y
  `load` (Locust).
- **Sin Redis**: PostgreSQL es el único almacén (research R21). Agregar otro exige justificarlo en
  Complexity Tracking.

## Estructura

El código Python vive en `backend/`. En tasks.md, las rutas `app/`, `tests/`, `scripts/`,
`migrations/` y `seed/` son relativas a esa carpeta.

```text
backend/
  app/
    routers/       # HTTP: valida, autentica y llama a services; nunca toca la base
    services/      # Reglas de negocio y límites de transacción; sin FastAPI
    repositories/  # Solo SQL parametrizado; sin reglas de negocio
    schemas/       # Pydantic con extra="forbid"
    integrations/  # Pasarela de pago simulada y cliente de SQS
    handlers/      # Lambdas delgadas: api.py (Mangum), payments_consumer.py, ticker.py
  migrations/  seed/  scripts/  tests/{unit,integration,concurrency,security,contract,resilience,load,support}/
  Dockerfile (etapas runtime, dev y load)  pyproject.toml  uv.lock
infra/elasticmq.conf  docker-compose.yml  .env.example  contracts/openapi.json  ai/  docs/
template.yaml  api.http   # frontend/ se recortó por el plazo (T135 a T140)
```

## Comandos (ver quickstart.md)

```bash
docker compose up                          # db, migrate, sqs, sqs-ui, api, payments-consumer, ticker
docker compose --profile test run --rm tests   # pruebas en Linux (etapa dev, ./backend montado)
cd backend                                 # los comandos de uv se ejecutan desde backend/
uv run pytest -m "not load"                # pruebas contra el PostgreSQL de compose
uv run ruff check . && uv run ruff format --check . && uv run mypy --strict app
uv run pip-audit
uv run python scripts/issue_token.py --sub fan-1 --role fan   # JWT de desarrollo
uv run python scripts/export_openapi.py    # regenera contracts/openapi.json
docker compose --profile load up locust    # carga a escala reducida
```

En Windows, si `uv` no está en el PATH, `python -m uv` funciona igual.

## Reglas que no se rompen

- **El tiempo lo decide la base**: todo vencimiento usa `now()` en el SQL, nunca el reloj de la
  aplicación. Una reserva `ACTIVE` con `expires_at <= now()` se trata y se muestra como `EXPIRED`,
  aunque el ticker no la haya persistido.
- **Ninguna llamada de red con una transacción abierta**: ni a la pasarela ni a SQS. Los eventos
  salen por el outbox.
- **Orden de bloqueo**: `waiting_rooms` → `turns` → `reservations` → `purchases` → `seats` (por
  `id`) → `tickets`. Asientos con `FOR UPDATE NOWAIT`.
- **Idempotencia**: todo `POST` exige `Idempotency-Key`, que se guarda en la misma transacción que
  el efecto. Las respuestas de creación son **recibos inmutables**, sin estados que dependan del
  tiempo; el estado actual se consulta con `GET`.
- **Acceso de la sala**: se valida en `services/reservations.py`, dentro de la transacción que
  aparta, usando el `sub` del JWT. El cliente nunca envía un token de acceso. La sala no escribe en
  `reservations`.
- **Errores**: siempre Problem Details (`application/problem+json`) con tipos del catálogo del
  contrato. 401 si falta la identidad o no es válida; 403 si falta el permiso (rol, dueño o acceso
  de la sala). Sin trazas en las respuestas.
- **Datos sensibles**: nunca registrar ni devolver `payment_token`, JWT, `Authorization` ni datos
  personales. Solo identificadores opacos y `correlation_id`.
- **La duración de la reserva (300 s) es una constante**, no una configuración. La capacidad y la
  vigencia del acceso de la sala sí se configuran, por partido.
- **Las pruebas usan PostgreSQL real**. Solo la pasarela se simula. Los vencimientos se prueban
  moviendo `expires_at` o `access_expires_at` al pasado en la base, no con `sleep`.

## Flujo de trabajo

Spec Kit en orden: `/speckit-specify` → `/speckit-clarify` → `/speckit-plan` → `/speckit-tasks` →
`/speckit-analyze` → `/speckit-implement`.

- Los commits van por fase, según la constitución. Solo se hace commit cuando el usuario lo pide.
- La evidencia del uso de IA se guarda en `/ai`.
- El usuario prefiere que no se ejecuten los scripts de `.specify/scripts`: las rutas se toman de
  `.specify/feature.json`.
- `referencia/` está en `.gitignore` y contiene el enunciado del caso; no se publica.

## Cambios recientes

- 2026-12-11: fases 2 a 8 implementadas (T011 a T142, salvo el frontend). Son 185 pruebas en verde,
  más demos, Locust, `check_invariants.py`, `template.yaml` (SAM, WAF y alarmas), README con el
  análisis de capacidad y `ai/README.md`. El ciclo de admisión bloquea la sala con
  `FOR NO KEY UPDATE`.
- 2026-12-11: Setup implementado (T001 a T010): `backend/` con uv y `uv.lock`, Dockerfile de dos
  etapas, `docker-compose.yml` con `db` en el 5433 y `sqs` (ElasticMQ 1.7.1, DLQ con
  `maxReceiveCount` 3) y `.gitattributes` con `eol=lf`.
- 2026-12-11: plan técnico de la funcionalidad 001, con sala de espera en PostgreSQL, ticker de
  admisión, outbox hacia SQS, recibos inmutables y WAF como única pieza en Complexity Tracking.
- 2026-12-11: constitución v1.1.0 (Principio IX, sala de espera virtual).
- 2026-12-11: la spec suma asientos por zona, fila y número (hasta 4), la reserva tras un pago
  rechazado y la Historia 5 (sala de espera).
