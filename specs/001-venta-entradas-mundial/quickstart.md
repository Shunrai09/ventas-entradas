# Guía de validación (quickstart)

**Funcionalidad**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md) | **Contrato**:
[contracts/http-api.md](./contracts/http-api.md)

Esta guía describe cómo levantar el sistema y comprobar de punta a punta que cumple la spec. Los
comandos y archivos que menciona (`docker-compose.yml`, `scripts/`, `api.http`, `tests/`) se crean
en la implementación; aquí solo se fija qué deben permitir comprobar.

## Requisitos previos

- Docker con Docker Compose v2.
- Python 3.12 y [uv](https://docs.astral.sh/uv/) para las pruebas y los scripts. Los comandos
  `uv run` se ejecutan desde `backend/`. Sin Python en el host, las pruebas y la puerta de calidad
  corren en Linux con `docker compose --profile test run --rm tests`.
- Un cliente HTTP que lea `api.http` (REST Client de VS Code o JetBrains HTTP Client), o curl.

## 1. Levantar todo con un comando

```text
docker compose up
```

Resultado esperado:

| Servicio | Estado esperado |
|---|---|
| `db` | Sano; acepta conexiones en `localhost:5433` |
| `migrate` | Aplicó las migraciones y los datos iniciales (un partido con zonas, asientos y sala de capacidad 1 000 y acceso de 120 s) y terminó con código 0 |
| `sqs` | Expone en `localhost:9324` las colas `payments` y `payments-dlq` (y las de pruebas) |
| `sqs-ui` | Muestra las colas en `http://localhost:9325` |
| `api` | Responde en `http://localhost:8000` |
| `ticker` | Registra un ciclo por segundo |
| `payments-consumer` | Está esperando mensajes |

`GET http://localhost:8000/v1/health` responde 200.

## 2. Obtener tokens del emisor simulado

```text
uv run python scripts/issue_token.py --sub fan-1 --role fan
uv run python scripts/issue_token.py --sub fan-2 --role fan
uv run python scripts/issue_token.py --sub admin-1 --role admin
```

Cada comando imprime un JWT RS256 válido por 1 hora. `api.http` toma los tokens de variables.

## 3. Escenarios de punta a punta

En cada `POST` se envía una `Idempotency-Key` nueva, salvo donde se indica.

Para probar la sala con números chicos, antes de los escenarios se baja la capacidad de la sala del
partido de prueba a 1 con un `UPDATE` sobre `waiting_rooms` desde `psql` del contenedor
`db`. Así se comprueba además que la capacidad se ajusta sin cambiar código (Principio IX).

| # | Pasos | Resultado esperado | Requisitos |
|---|---|---|---|
| 1 | fan-1 hace `POST /v1/matches/{id}/turns` | 201 con `Location` y `Retry-After`. Tras ~1 s, `GET` sobre el turno da `ADMITTED` con `access_expires_at` igual a la admisión más 120 s y `server_time`. | FR-030, FR-031, FR-033, FR-034 |
| 2 | fan-2 ingresa | 201. `GET` da `WAITING`, `position` 1 y `Retry-After: 3` | FR-031, FR-033, SC-016 |
| 3 | fan-2 aparta 2 asientos | 403 `waiting-room-access-required` con `turn_state` y `position` | FR-030, Principio IX |
| 4 | fan-1 repite el ingreso con otra clave | 200 con el mismo `turn_id` | FR-032 |
| 5 | fan-1 aparta 5 asientos | 422 `validation-error` | FR-006 |
| 6 | fan-1 aparta 2 asientos (zona, fila, número) | 201 con `expires_at = created_at + 300 s`. `GET /v1/reservations/{id}` da `ACTIVE` y `server_time`. | FR-001, FR-003, FR-004 |
| 7 | fan-1 repite el mismo `POST` con la misma clave y el mismo cuerpo | 201 con el mismo recibo, sin una segunda reserva | FR-008, R10 |
| 8 | Lo mismo con otro cuerpo | 422 `idempotency-key-mismatch` | Principio III |
| 9 | fan-1 confirma con `tok_decline` | 202. En ≤ 30 s, `GET` sobre la compra da `REJECTED` y la reserva sigue `ACTIVE` | FR-015, SC-008 |
| 10 | fan-1 confirma de nuevo con `tok_approve` (otra clave) | 202. Luego compra `CONFIRMED`, reserva `CONFIRMED`; el turno pasa a `ENDED` (`PURCHASED`) y fan-2 queda `ADMITTED` en menos de 5 s | FR-012, FR-035, FR-036, SC-015 |
| 11 | Dos confirmaciones simultáneas con claves distintas sobre una reserva nueva | Una responde 202 y la otra 409 `purchase-already-exists` con `purchase_url`; un solo cobro | FR-011, SC-002, R11 |
| 12 | fan-2 consulta la compra de fan-1 | 403 `forbidden`, sin datos de la compra | FR-020, SC-010 |
| 13 | Sin token, o con un token vencido | 401 `unauthorized` con `WWW-Authenticate: Bearer` | FR-028, Principio V |
| 14 | admin aparta o ingresa a la sala | 403 `forbidden` | FR-022, FR-037 |
| 15 | admin hace `GET /v1/matches/{id}/turns` | 200 con `summary` (`capacity`, `waiting_count`, `admitted_count`) y turnos paginados | FR-037 |

## 4. Vencimiento con el ticker detenido

1. `docker compose stop ticker`.
2. Con una reserva activa y un turno admitido sin usar, se fijan `expires_at` y
   `access_expires_at` en el pasado con un `UPDATE` directo en la base.
3. Resultados esperados:
   - `GET` sobre la reserva da `EXPIRED`, nunca `ACTIVE` (FR-019, SC-004).
   - Otro aficionado admitido puede apartar esos asientos de inmediato (FR-024, SC-003).
   - Comprar la reserva vencida da 409 `reservation-expired` (FR-014).
   - `GET` sobre el turno da `ENDED` (`ACCESS_EXPIRED`), y apartar con ese turno da 403 (FR-034).
4. `docker compose start ticker`: en unos segundos, los estados quedan persistidos y la sala admite
   al siguiente en espera.

## 5. Fallas de la pasarela y DLQ

| Token | Resultado esperado |
|---|---|
| `tok_flaky` | Los logs del consumidor muestran 2 reintentos (1 s y 2 s) con el mismo `correlation_id`, y la compra queda `CONFIRMED` (FR-016) |
| `tok_timeout` | Se agotan los reintentos; tras 3 recepciones el mensaje llega a `payments-dlq`, y la compra se muestra `EXPIRED` al vencer la reserva, con `refund_status = PENDING` por cobro incierto (FR-017, R12) |
| `tok_slow`, con un retraso mayor que el tiempo restante de la reserva | Compra `EXPIRED` y `refund_status` que pasa a `REFUNDED` (FR-013) |

## 6. Pruebas automáticas

```text
uv run pytest -m "not load"           # unitarias, integración, concurrencia, idempotencia, seguridad y contrato
uv run pytest -m concurrency          # solo concurrencia
docker compose --profile test run --rm tests   # lo mismo, en Linux
```

Resultados esperados (Principio VIII):

| Prueba | Resultado |
|---|---|
| Apartar el mismo asiento | 1 000 solicitudes: 1 éxito, 999 respuestas 409 y un solo dueño en la base (SC-001) |
| Confirmar dos veces | Dos confirmaciones simultáneas: un cobro y un juego de entradas (SC-002) |
| Ingresos simultáneos | Con capacidad N y M > N ingresos: exactamente N admitidos; con admisiones y fines de turno concurrentes, nunca más de N (SC-013) |
| Ingreso duplicado | El mismo usuario ingresando 20 veces en paralelo: un solo turno (FR-032) |
| Mensaje SQS duplicado | Procesado dos veces: un solo efecto |
| Contrato | `contracts/openapi.json` regenerado sin diferencias |

## 7. Carga a escala reducida

```text
docker compose --profile load up locust
```

Perfiles A (sala) y B (compra) de [research R20](./research.md#r20-prueba-de-carga-a-escala-reducida).
Al terminar se ejecuta la verificación de invariantes:

```text
uv run python scripts/check_invariants.py
```

Resultado esperado: cero asientos con más de una entrada, el máximo de admitidos muestreado ≤ la
capacidad, ninguna compra `PENDING` con la reserva vencida, y el p95 de apartar y del estado del
turno dentro de SC-006 y SC-016. Las cifras se copian al análisis de capacidad del README.

## 8. Puerta de calidad

```text
uv run ruff check . && uv run ruff format --check .
uv run mypy --strict app
uv run pytest -m "not load"
uv run pip-audit
```

Todos deben terminar sin errores antes del commit que cierra cada fase de implementación.
