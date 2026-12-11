# Uso de IA en Ventas-Entradas

Evidencia del uso de IA que pide la constitución
([.specify/memory/constitution.md](../.specify/memory/constitution.md)). Versión final, completada
en Polish (tarea T134 de [tasks.md](../specs/001-venta-entradas-mundial/tasks.md)).

## 1. Enfoque y fases de Spec Kit

El proyecto sigue GitHub Spec Kit: primero la constitución y la especificación, después el diseño y
las tareas, y recién entonces el código. Cada artefacto lo genera la IA a partir de un prompt del
autor, que lo revisa, lo corrige o lo rechaza antes de pasar a la fase siguiente.

| Fase | Comando | Resultado |
|---|---|---|
| Constitución | `/speckit-constitution` | v1.1.0: nueve principios, entre ellos el IX (sala de espera virtual) |
| Especificación | `/speckit-specify` | [spec.md](../specs/001-venta-entradas-mundial/spec.md): historias US1 a US5, FR-001 a FR-037, SC-001 a SC-016 |
| Aclaraciones | `/speckit-clarify` | Vigencia del acceso de la sala: 2 minutos (FR-034) |
| Checklist | `/speckit-checklist` | [concurrencia-seguridad.md](../specs/001-venta-entradas-mundial/checklists/concurrencia-seguridad.md): calidad de los requisitos de concurrencia, idempotencia, vencimiento y seguridad |
| Plan | `/speckit-plan` | [plan.md](../specs/001-venta-entradas-mundial/plan.md), research.md (R1 a R26), data-model.md, contratos y quickstart.md |
| Tareas | `/speckit-tasks` | [tasks.md](../specs/001-venta-entradas-mundial/tasks.md), organizado por historia |
| Análisis | `/speckit-analyze` | [analysis.md](../specs/001-venta-entradas-mundial/analysis.md): 5 hallazgos CRITICAL y 6 HIGH corregidos; tasks.md queda con 142 tareas |
| Implementación | `/speckit-implement` | Fase 1 (Setup) y, en una sola sesión por el plazo, fases 2 a 8 (T011 a T142, salvo el frontend). Ver la bitácora al final |

## 2. Herramientas y modelos

- **Claude Code** (extensión de VS Code), con los comandos de Spec Kit instalados en `.claude/skills/`.
- **Modelo**: Claude Opus 5.5 (`claude-opus-5-5`) en la implementación (Setup y fases 2 a 8). El
  modelo de las sesiones de especificación y plan lo confirma el autor.
- **Herramientas que la IA ejecutó para verificar su trabajo**: uv, ruff, mypy, pytest, pip-audit,
  cfn-lint, Locust, Docker Compose y scripts de Python de un solo uso para validar el formato de
  tasks.md y la cobertura de requisitos (guardados fuera del repositorio). Por Windows App Control,
  que bloquea los ejecutables de `.venv` en el host, toda la puerta de calidad corrió en el
  contenedor `tests`.

## 3. Artefactos

- [CLAUDE.md](../CLAUDE.md): contexto permanente para la IA (stack, estructura, comandos y reglas
  que no se rompen). Se actualiza en cada fase.
- Prompts clave del autor, en orden:
  1. `/speckit-specify`: completar las historias con asientos por zona, fila y número (hasta 4),
     reserva de 5 minutos, asientos retenidos tras un pago rechazado hasta el fin de la reserva, y
     sala de espera virtual (1 000 compran y 199 000 esperan).
  2. `/speckit-clarify`: respuesta "A", acceso de 2 minutos para apartar.
  3. `/speckit-constitution`: agregar el principio "Gestión de demanda y sala de espera virtual" con
     diez reglas, sin debilitar los principios anteriores.
  4. `/speckit-checklist`: revisar la calidad de los requisitos de concurrencia, idempotencia,
     vencimiento y seguridad (401 frente a 403, acceso solo del dueño) y señalar los no medibles.
  5. `/speckit-plan`: plan con la sala de espera para 200 000 en espera y 1 000 accesos, evaluando
     alternativas, sin Redis salvo que PostgreSQL no alcance, con análisis de capacidad y sin tocar
     los principios de consistencia ni de idempotencia.
  6. `/speckit-tasks`: tareas por historia (US1 a US5), pruebas antes que la implementación contra
     PostgreSQL real, con las pruebas del Principio VIII y una fase de pulido.
  7. `/speckit-analyze`: corregir los hallazgos CRITICAL y HIGH, comprobar FR-030 a FR-037 y
     SC-013 a SC-016 y que ninguna tarea contradiga el Principio IX.
  8. `/speckit-implement`: solo Setup, con `backend/`, grupos de uv, `infra/elasticmq.conf`,
     Dockerfile de dos etapas y `docker-compose.yml` con PostgreSQL en el 5433.
  9. "Me falta terminar desde P10 hasta P33, quiero hacerlo todo en una tarea porque se termina la
     fecha limite": implementar T011 a T142 de una vez. Si falta tiempo, recortar primero el
     frontend y después las demos; nunca las pruebas del Principio VIII, la plantilla SAM, el
     README con el análisis de capacidad, `contracts/openapi.json`, `api.http` ni `/ai`. El
     despliegue real (P33) lo hace el autor.

## 4. Propuestas de la IA corregidas o rechazadas

| # | Propuesta de la IA | Qué pasó | Cómo se verificó |
|---|---|---|---|
| 1 | Ejecutar los scripts de PowerShell de Spec Kit (`.specify/scripts`) para ubicar la funcionalidad | El autor lo rechazó. Las rutas se toman de `.specify/feature.json` | Todos los artefactos quedaron en `specs/001-venta-entradas-mundial/`, la ruta del archivo |
| 2 | Primera versión de data-model.md | El autor rechazó la escritura; se generó una versión nueva | Revisión del autor antes de aceptarla |
| 3 | Tarea que exigía el acceso de la sala al apartar (hoy T116) | `/speckit-analyze` encontró que devolvía 409 en lugar de 403 con el acceso vencido y una reserva activa, contra los Principios V y IX. Se corrigió en spec, plan, research, contrato y tareas | Relectura de los principios y búsqueda en tasks.md de toda regla de acceso (hallazgo C1 de analysis.md) |
| 4 | Plan "sin frontend" con tareas de Angular, y FR-008 en conflicto con FR-019 | Corregido en el análisis (hallazgos I1 e I2) | Revisión cruzada spec, plan y tareas |
| 5 | En Setup, la interfaz de ElasticMQ en el puerto 9325 del mismo servidor (`rest-stats`) | ElasticMQ 1.7.1 ya no la incluye: el puerto quedaba sin respuesta. Se pasó a un servicio aparte, `sqs-ui` | `curl` al 9325 sin respuesta, lectura de la configuración por defecto dentro del jar de ElasticMQ y de la imagen `softwaremill/elasticmq-ui` |
| 6 | En Setup, el rango `pydantic>=2` sin cota superior | Se fijó `>=2.14.4,<3` para exigir Pydantic v2; el lock se regeneró | `uv lock --check` sin diferencias |
| 7 | Fábrica de pruebas que armaba filas con `ARRAY[%s]` | psycopg ya adapta la lista como arreglo: quedaba un arreglo de dos dimensiones y `row_label` nulo. Se cambió a `(%s::text[])[r]` | `NotNullViolation` en la primera corrida; las pruebas pasan tras el cambio |
| 8 | Dejar el 422 automático de FastAPI en el OpenAPI | Publicaba `HTTPValidationError`, fuera del catálogo del contrato. Se reemplazó por Problem Details en un `openapi()` propio | `tests/contract/test_openapi_snapshot.py` |
| 9 | Devolver el recibo guardado en `jsonb` tal cual | `jsonb` reordena las claves y la repetición no era idéntica byte a byte. Se serializa con `sort_keys` | Prueba de repetición con la misma clave |
| 10 | Una excepción en la prueba de capas para el SQL de `services/health.py` | Rechazada: el SQL pasó a `repositories/health.py` y la excepción se quitó | `tests/unit/test_architecture.py` sin excepciones |
| 11 | Sondeo largo de 10 s en el consumidor local | Superaba el `read_timeout` de 5 s del cliente de SQS: el consumidor nunca procesaba mensajes en compose (las pruebas llaman al handler directo y no lo detectaban). Se bajó a 4 s | `scripts/demo_flow.py` dejaba la compra en `PENDING`; tras el cambio llega a `REJECTED` y luego a `CONFIRMED` |
| 12 | Ciclo de admisión con `FOR UPDATE` sobre la sala | Chocaba con el `FOR KEY SHARE` de la FK de cada ingreso: los ingresos esperaban a cada ciclo (p95 de 34 s en la carga). Se cambió a `FOR NO KEY UPDATE` | Carga de 1 000 usuarios: p95 de ingreso de 390 ms; 185 pruebas en verde |
| 13 | Firmar cada JWT de Locust pasando el PEM | Recargaba y validaba la clave RSA en cada firma y congelaba el generador de carga. Se carga una vez | Mínimos de ~2,6 s que desaparecen tras el cambio |
| 14 | Pool de 2 conexiones también en compose | Es el valor de Lambda (un contenedor por petición); en compose un proceso atiende muchas. Se fijó 20 solo en compose | Carga de 1 000 usuarios sin fallas |

Además, durante la carga, un `TRUNCATE ... CASCADE` que la IA lanzó para limpiar datos de la venta
vació también `seats` en la base local. No afectó al código ni a las pruebas (usan `ventas_test`);
se restauró con el servicio `migrate`, que es idempotente.

El autor también ajustó el plan al pedir Setup: código en `backend/`, `infra/elasticmq.conf`,
servicios `db` y `sqs`, PostgreSQL en el puerto 5433 y `maxReceiveCount` 3 (el plan decía 5). Plan,
research, contrato de colas, quickstart, tasks.md y CLAUDE.md se actualizaron para que coincidan.

## 5. Tokens y costo aproximados

Los datos exactos los da Claude Code (`/cost` en la CLI o el uso de la cuenta) y los completa el
autor. Como orden de magnitud, la implementación de las fases 2 a 8 fue una sola sesión larga, con
varios resúmenes automáticos del contexto, en la que la mayor parte de los tokens fue lectura de
artefactos de Spec Kit, del código y de la salida de las pruebas.

## 6. Qué no se delegó

- Las decisiones de alcance y de producto: la vigencia de 2 minutos del acceso, la capacidad de la
  sala y qué hallazgos corregir.
- La estructura del repositorio y la configuración de la cola (`backend/`, puerto 5433,
  `maxReceiveCount` 3).
- La aprobación de cada fase y los commits, que hace el autor.
- El despliegue en AWS (P33): la IA no recibe credenciales de AWS ni despliega.
- La lectura del enunciado del caso, que está en `referencia/` y no se publica.

## Bitácora de fases de implementación

### Fase 1: Setup (2026-12-11)

Tareas T001 a T010. Archivos: `backend/` (pyproject.toml, uv.lock, Dockerfile, .dockerignore,
paquetes vacíos y `scripts/issue_token.py`), `infra/elasticmq.conf`, `docker-compose.yml`,
`.env.example`, `.gitignore`, `.gitattributes` y este documento.

Verificación:

| Comprobación | Resultado |
|---|---|
| `uv lock --check` | Sin diferencias (111 paquetes) |
| `uv run ruff check .` y `uv run ruff format --check .` | Sin errores |
| `uv run mypy --strict app` (y `scripts/`) | Sin errores |
| `uv run pip-audit` | Sin vulnerabilidades conocidas |
| `docker compose config` | Válido |
| `docker compose build api tests` | Imágenes `runtime` (usuario `app`, sin herramientas de desarrollo) y `dev` construidas |
| Puerta de calidad en la imagen `dev`, con `./backend` montado | ruff, formato y `mypy --strict` sin errores en Linux |
| `docker compose up -d db sqs` | `db` sano y accesible en `localhost:5433`; `sqs` con `payments`, `payments-dlq`, `payments-test` y `payments-test-dlq`, visibilidad de 180 s y 2 s, y `maxReceiveCount` 3 |
| `scripts/issue_token.py` | Crea el par de claves y emite un RS256 que valida con `iss`, `aud` y 1 hora de vigencia |

Pendiente para Foundational: las migraciones y el seed, que aplica el servicio `migrate` (no se
levantó en Setup porque `backend/migrations/` está vacío), y `app.main` y los handlers, que
necesitan `api`, `ticker` y `payments-consumer` para arrancar.

### Fases 2 a 8: Foundational, Historias 1 a 5 y Polish (2026-12-11)

Tareas T011 a T142, en una sola sesión por el plazo. Se recortó el frontend (T135 a T140), como
prevé el orden de recorte de tasks.md; el README lo declara.

| Fase | Resultado |
|---|---|
| Foundational | 5 migraciones (catálogo, reservas y asientos, compras y entradas, idempotencia y outbox, sala de espera), seed de 40 000 asientos, configuración, Problem Details, observabilidad, pool de la base, JWT, outbox, ticker y consumidor |
| US1 Apartar | Acceso de la sala, tope de 4, `FOR UPDATE NOWAIT`, todo o nada, recibos idempotentes |
| US2 Comprar | 202 con outbox, cobro fuera de la transacción con reintentos de 1, 2 y 4 s, aprobado tardío con reembolso, DLQ |
| US3 Consultar | Estados proyectados con `now()`, listados con cursor, dueño o administrador |
| US4 Vencer | Vencimiento diferido y del ticker, conciliación de cobros inciertos |
| US5 Sala | Ingreso, posición con marca de agua, `Retry-After` por tramos, ciclo de admisión, fin de turnos |
| Polish | Demos, `api.http`, Locust y `check_invariants.py`, `template.yaml` (SAM, WAF, throttling, alarmas), `check_throttling.py`, docs y README |

Verificación final (T141 y T142):

| Comprobación | Resultado |
|---|---|
| `ruff check` y `ruff format --check` | Sin errores |
| `mypy --strict app` | Sin errores en 47 archivos |
| `pytest -m "not load"` | 185 pruebas pasan en 118 s, con SC-001 (1 000 aficionados por el mismo asiento: 1×201 y 999×409) |
| `scripts/export_openapi.py --check` | `contracts/openapi.json` al día |
| `pip-audit` | Sin vulnerabilidades conocidas |
| `cfn-lint template.yaml` | Sin hallazgos. `sam validate --lint` no se corrió: SAM CLI no está instalado |
| `docker compose up --build` | Todos los servicios arriba; `/v1/health` responde `ok` |
| `scripts/demo_flow.py` | Ingreso, admisión, apartado, `tok_decline` → `REJECTED` con la reserva `ACTIVE`, `tok_approve` → `CONFIRMED`, turno `ENDED (PURCHASED)` |
| `scripts/demo_waiting_room.py` | Capacidad 1: posiciones 1, 2 y 3; 403 a quien espera; al comprar, se admite al siguiente |
| `scripts/demo_contention.py` | 1 000 aficionados: 1×201 y 999×409 en 5 s; un dueño en la base |
| Locust, 1 000 usuarios, capacidad 100 | 15 581 peticiones sin fallas; p95 total 220 ms; invariantes OK (máximo 100/100 accesos, 0 asientos duplicados, 0 compras colgadas). Detalle en el README y en `docs/carga/` |

Quickstart: los escenarios de las secciones 1 a 8 quedaron cubiertos por las demos, por la carga y
por las pruebas automatizadas (vencimiento con el ticker detenido, fallas de la pasarela, DLQ y
dependencias caídas). No se recorrieron uno por uno con `curl`; `api.http` tiene todas las
peticiones para hacerlo.
