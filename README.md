# Ventas-Entradas

Backend para vender las entradas de un partido del Mundial: **40 000 asientos y 200 000 aficionados
en los primeros 10 minutos**. Tiene una sala de espera virtual (1 000 accesos simultáneos), reservas
de 5 minutos y compra asíncrona con una pasarela simulada, y garantiza **cero sobreventa**.

- **Stack:** Python 3.12, FastAPI, PostgreSQL y SQS.
- **Despliegue:** AWS Lambda con AWS SAM.
- **Local:** todo corre con `docker compose`.

| Documento | Contenido |
|---|---|
| [docs/architecture.md](docs/architecture.md) | Diagramas de componentes, entidades, estados y secuencia; orden de bloqueo |
| [specs/001-venta-entradas-mundial/](specs/001-venta-entradas-mundial/) | Spec, plan, research (R1 a R26), modelo de datos, contratos, quickstart y tareas (Spec Kit) |
| [contracts/openapi.json](contracts/openapi.json) | OpenAPI 3.1 generado desde el código; una prueba verifica que está al día |
| [api.http](api.http) | Todas las peticiones del contrato, en el orden de los escenarios |
| [template.yaml](template.yaml) | AWS SAM: API, Lambdas, SQS y DLQ, WAF, throttling y alarmas |
| [ai/README.md](ai/README.md) | Evidencia del uso de IA |
| [.specify/memory/constitution.md](.specify/memory/constitution.md) | Los nueve principios del proyecto |

## Arranque en un comando

Requisito: Docker Desktop.

```bash
docker compose up --build
```

Levanta los servicios:

- PostgreSQL 16 en `localhost:5433`, con las migraciones aplicadas por `migrate` y un partido de
  40 000 asientos cargado.
- ElasticMQ (SQS) en `localhost:9324`, con su interfaz en `localhost:9325`.
- La API en `http://localhost:8000`.
- El ticker y el consumidor de pagos.

Comprobación:

```bash
curl http://localhost:8000/v1/health                      # {"status":"ok"}
docker compose exec api python scripts/issue_token.py --sub fan-1 --role fan   # JWT de desarrollo
```

Las claves RS256 de desarrollo se crean en `.dev-keys/`, que está en `.gitignore`. Si el contenedor
`api` no puede leerlas, haga `chmod 644 .dev-keys/jwt_private.pem`: son claves de desarrollo, nunca
de producción.

### Demos contra la API de compose

```bash
docker compose exec api python scripts/demo_flow.py          # ingreso → admisión → apartado → pago rechazado → aprobado
docker compose exec api python scripts/demo_contention.py    # 1 000 aficionados por el mismo asiento: 1×201 y 999×409
docker compose exec api python scripts/demo_waiting_room.py  # capacidad 1: posiciones, 403 a quien espera, admisión al liberarse
docker compose exec api python scripts/check_invariants.py   # sobreventa, capacidad de la sala y compras colgadas
```

Las demos de contienda y de sala crean su propio partido, así que no tocan el del seed.

## Cómo probar

```bash
docker compose --profile test run --rm tests                 # pytest contra PostgreSQL real (base ventas_test)
docker compose --profile test run --rm tests sh -c \
  "ruff check . && ruff format --check . && mypy --strict app && python scripts/export_openapi.py --check && pytest -m 'not load' && pip-audit"
docker compose --profile load up locust                      # carga a escala reducida, interfaz en http://localhost:8089
```

Con `uv` en el host: `cd backend && uv run pytest -m "not load"` (ver
[quickstart.md](specs/001-venta-entradas-mundial/quickstart.md)). En este equipo, Windows App
Control bloquea los ejecutables de `.venv`, por eso la puerta de calidad corre en el contenedor
`tests` (etapa `dev` del Dockerfile, con `./backend` montado).

| Grupo | Qué prueba |
|---|---|
| `tests/unit/` | Reintentos, JWT, idempotencia, cursores, pasarela, política de la sala y reglas de capas (Principio VII) |
| `tests/integration/` | Cada historia contra PostgreSQL: apartar, comprar, consultar, vencer sin ticker, sala, acceso, outbox y ticker |
| `tests/concurrency/` | **SC-001**: 1 000 aficionados admitidos por el mismo asiento dan exactamente 1×201 y 999×409. También doble confirmación, vencimientos en paralelo y capacidad de la sala bajo ingresos y fines simultáneos |
| `tests/security/` | 401 frente a 403, dueño, rol y acceso de la sala |
| `tests/contract/` | OpenAPI al día, rutas, códigos y `Location`, `Idempotency-Key` obligatoria, recibos y estados del contrato |
| `tests/resilience/` | DLQ y reenvío sin doble cobro; base caída o saturada → 503 con `Retry-After`; SQS caída → el outbox reintenta |

Los vencimientos se prueban moviendo `expires_at` o `access_expires_at` al pasado en la base, nunca
con `sleep`. Solo la pasarela de pago se simula; se comporta según el token:

| Token | Comportamiento |
|---|---|
| `tok_approve` | Aprueba |
| `tok_decline` | Rechaza |
| `tok_flaky` | Falla de forma temporal y luego aprueba |
| `tok_timeout` | No responde a tiempo |
| `tok_slow` | Aprueba tarde |

## Supuestos

Vienen de la sección Supuestos de la [spec](specs/001-venta-entradas-mundial/spec.md):

- **Reserva y compra:**
  - La reserva dura 300 s, sin extensiones; es una constante, no una configuración.
  - Una compra solo se confirma si el pago se aprueba antes de `expires_at`.
  - Un aprobado tardío se reembolsa.
- **Límite de asientos:** hasta 4 por aficionado y partido, sumando la reserva activa y las entradas
  compradas.
- **Catálogo:** partido, zonas, asientos y precios se cargan con el seed.
  - Tribuna: 40 filas a 250.
  - Preferencia: 56 filas a 150.
  - General: 64 filas a 80.
  - Cada fila tiene 250 asientos.
- **Sala de espera:**
  - Admite por orden de llegada.
  - La capacidad (1 000) y la vigencia del acceso (120 s) se configuran por partido en
    `waiting_rooms`.
  - Se pueden cambiar con un `UPDATE`, sin redesplegar.
- **Identidad:** la emite Cognito en AWS y un emisor simulado con RS256 en local.
  - Los roles salen de `cognito:groups`.
  - El registro de usuarios queda fuera.
- **Resultados:** el aficionado consulta su estado; no hay notificaciones.
- **Volúmenes:** los de diseño se verifican con el análisis de capacidad y con carga a escala
  reducida, no con una prueba a escala real.

## Decisiones principales

Cada decisión tiene sus alternativas descartadas en
[research.md](specs/001-venta-entradas-mundial/research.md).

1. **PostgreSQL como único almacén, sin Redis (R21).**
   - La sala, el inventario, la idempotencia y el outbox viven en la misma base.
   - Así el acceso de la sala se valida en la misma transacción que aparta.
   - El análisis de capacidad muestra que unas 1,6 vCPU alcanzan.
2. **Cero sobreventa en la base (Principio I).**
   - Las restricciones `UNIQUE` y `CHECK` son la garantía final.
   - Los asientos se bloquean con `FOR UPDATE NOWAIT` en orden de `id`: el que pierde recibe 409 al
     instante y no queda esperando.
   - Todo se aparta o nada.
3. **El tiempo lo decide `now()` de PostgreSQL.**
   - Una reserva vencida se trata como vencida aunque el ticker no lo haya persistido; también se
     vence en forma diferida al apartar o al ingresar.
4. **Compra asíncrona con outbox.**
   - `POST` responde 202 y escribe la compra y el evento en la misma transacción.
   - El ticker publica en SQS; el consumidor cobra fuera de toda transacción, con clave de
     idempotencia `purchase_id`.
   - Si el pago se aprueba después del vencimiento, se reembolsa.
5. **Idempotencia en todo `POST`.**
   - La `Idempotency-Key` se guarda en la misma transacción que el efecto.
   - La respuesta es un recibo inmutable: una repetición devuelve los mismos bytes con
     `Idempotent-Replayed: true`.
   - El estado actual se consulta con `GET`.
6. **Sala de espera como fila en la base (R2 a R7).**
   - La posición se calcula con una secuencia y una marca de agua, en una lectura por PK.
   - El ciclo de admisión corre cada segundo, serializado por la fila de la sala.
   - `Retry-After` (3, 15 o 60 s) depende de la posición.
7. **Capas estrictas (Principio VII):** `routers` → `services` → `repositories`, con SQL
   parametrizado y sin ORM.
8. **Errores siempre como Problem Details.**
   - Usan el catálogo del contrato, con `next_step` y `correlation_id`.
   - Ni trazas, ni `payment_token`, ni JWT en respuestas o logs.

## Análisis de capacidad

El análisis completo está en
[research.md, R21](specs/001-venta-entradas-mundial/research.md#r21-análisis-de-capacidad-principio-ix).

**Diseño (200 000 aficionados, ráfagas de 3 000 ingresos/s y 1 000 accesos simultáneos):**

| Endpoint | Pico (pet./s) | Duración estimada | Lambdas concurrentes |
|---|---|---|---|
| `POST /turns` (ingreso) | 3 000 durante 60 a 90 s | 25 ms | 75 |
| `GET /turns/{id}` (posición) | 4 100 | 10 ms | 41 |
| `POST /reservations` | 50 (más los 409) | 30 ms | 2 |
| `POST /purchases` | 30 | 25 ms | 1 |
| Consultas de reserva y compra | 250 | 10 ms | 3 |
| **API total** | **~7 450** | | **~125 de media, ~250 con picos (reservadas: 400)** |
| Consumidor de pagos | 30 mensajes/s | ~500 ms | 15 (tope `MaximumConcurrency` 30) |

**Base de datos:**

- Unas 1,6 vCPU en total: 0,9 de inserciones, 0,45 de lecturas y 0,25 del resto. Es un 20 % de una
  `db.r6g.2xlarge`.
- Unas 25 transacciones concurrentes reales, contra unas 200 conexiones de RDS Proxy hacia la base.

**Ritmo de venta:**

- 1 000 lugares ÷ 2 a 3 minutos por turno ≈ 5,5 a 8 admisiones/s.
- Las 40 000 entradas, unas 16 000 compras de 2,5 asientos, se venden en 25 a 40 minutos.
- La plataforma confirma mucho más que los 67 asientos/s de SC-007: con 30 consumidores y ~300 ms
  por cobro, unos 100 cobros/s, es decir, unos 250 asientos/s.
- El límite real es el ritmo de compra de las personas admitidas.

**Throttling de API Gateway (`template.yaml`):**

- Etapa: 8 000/s con ráfaga de 4 000.
- Ingreso: 3 000/s.
- Posición: 5 000/s.
- Apartar: 300/s.
- Comprar: 200/s.
- Listados: 500/s.

WAF agrega 300 peticiones cada 5 min por `Authorization` y 2 000 por IP. El exceso recibe 429 Problem
Details con `Retry-After`. Si llegan los 200 000 en 10 s, todos ingresan en unos 70 s a 3 000/s.

**Qué falla primero:**

1. Sin RDS Proxy, se agotan las conexiones.
2. Si los clientes ignoran `Retry-After`, se llega al throttling de etapa; WAF frena a cada usuario.
3. Con la base por encima del 60 % de CPU, el estado se lee de una réplica.

### Resultados a escala reducida (Locust, `docker compose`, una laptop)

Prueba: 1 000 usuarios virtuales que llegan a 50/s durante 60 s. La sala tiene capacidad 100 (1/10
de la de diseño). El 30 % de los apartados va a 20 asientos "calientes". Los pagos se reparten entre
`tok_approve`, `tok_decline` y `tok_flaky`. La API es un solo proceso de uvicorn. La evidencia está en
[docs/carga/](docs/carga/).

| Endpoint | Peticiones | Fallas | p50 | p95 | p99 |
|---|---|---|---|---|---|
| `POST turns` | 1 000 | 0 | 260 ms | 390 ms | 460 ms |
| `GET turn` | 14 225 | 0 | 53 ms | 170 ms | 220 ms |
| `POST reservations` | 208 | 0 | 58 ms | 270 ms | 330 ms |
| `POST purchases` | 148 | 0 | 35 ms | 140 ms | 290 ms |
| **Total** | **15 581 (260/s)** | **0** | 57 ms | 220 ms | 330 ms |

Invariantes, muestreados cada 100 ms durante la prueba (`scripts/check_invariants.py`):

- El máximo de accesos vigentes fue **100 sobre una capacidad de 100** (SC-013).
- **0 asientos con más de una entrada** (SC-001).
- **0 compras `PENDING` con la reserva vencida** (SC-008).

La demo de contienda con 1 000 aficionados dio 1×201 y 999×409 en 5 s.

**Lectura de los resultados:**

- **SC-006:** el p95 de apartar fue 270 ms, contra un límite de 2 s.
- **SC-016:** el p95 de la posición fue 170 ms, contra un límite de 1 s.
- **Extrapolación:** cada Lambda atiende una petición a la vez y escala de forma horizontal, así que
  el límite pasa a ser la base, con un costo por petición dominado por una o dos sentencias
  indexadas. En local, un solo proceso compartía CPU con PostgreSQL, Locust y el resto de los
  servicios.
- **SC-009** (429 en menos de 1 s) no se puede medir en local, porque no hay API Gateway ni WAF. Se
  verifica con `scripts/check_throttling.py` contra una etapa desplegada.

**Dos correcciones que salieron de la carga.** En la primera corrida, el p95 de ingreso fue de 34 s.

1. **Bloqueo en la base.** El ciclo de admisión bloqueaba la sala con `FOR UPDATE`, que choca con el
   `FOR KEY SHARE` que toma la FK de cada `INSERT` en `turns`: los ingresos esperaban a cada ciclo.
   Ahora usa `FOR NO KEY UPDATE`, que sigue serializando los ciclos entre sí.
2. **Generador de carga.** Locust recargaba la clave RSA en cada firma de JWT.
3. **Pool de conexiones.** Además, en compose la API usa un pool de 20 conexiones. En Lambda queda
   en 2, una por contenedor.

## Desviaciones (Complexity Tracking)

| Desviación | Motivo |
|---|---|
| **AWS WAF** | Es la única pieza fuera de las restricciones técnicas. FR-027 pide limitar por aficionado, y API Gateway solo limita por etapa, ruta o clave de API. No existe en local. |
| **Cancelar una reserva** queda fuera de alcance | El estado `CANCELLED` existe en el esquema, pero no la transición. Según el Principio II, cancelar no liberaría los asientos antes de `expires_at`, así que no cambia la disponibilidad. Queda como siguiente paso. |
| **`405 method-not-allowed`** | Se agregó al catálogo de Problem Details para que un método no soportado también responda en el formato del contrato y no con el 405 por defecto de Starlette. No está en `contracts/http-api.md`. |
| **Pool de 20 conexiones en compose** | Solo en local, donde un proceso de uvicorn atiende muchas peticiones a la vez. En AWS el valor es 2 por contenedor. |

## Fuera de alcance y pendientes

- **Frontend Angular (T135 a T140):** se recortó por el plazo, como prevé el orden de recorte de
  tasks.md. Todas las funciones se usan desde la API: `api.http`, las demos y Swagger en
  `http://localhost:8000/docs`.
- **Despliegue real en AWS (P33):**
  - Lo hace el autor con `sam build && sam deploy --guided`, porque la IA no recibe credenciales de
    AWS.
  - La plantilla espera la VPC, RDS Proxy, el secreto de la base y el user pool de Cognito como
    parámetros.
  - Antes de desplegar, conviene correr `sam validate --lint`.
  - Después, `scripts/check_throttling.py` contra la etapa.
- **Validación de la plantilla:**
  - `cfn-lint` se corrió en el contenedor `tests`.
  - `sam validate` no se corrió, porque SAM CLI no está instalado en este equipo.
- **Siguientes pasos del producto:**
  - Ver los asientos disponibles y la lista de partidos.
  - Cancelar reservas.
  - Una fila previa a la apertura con orden aleatorio.
  - Notificaciones.
  - Administrar el catálogo.
