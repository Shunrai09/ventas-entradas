# Análisis de consistencia: Venta de entradas del Mundial

**Fecha**: 2026-12-11 | **Comando**: `/speckit-analyze` | **Constitución**: v1.1.0

**Artefactos analizados**: [spec.md](./spec.md), [plan.md](./plan.md), [tasks.md](./tasks.md),
[data-model.md](./data-model.md), [research.md](./research.md),
[contracts/http-api.md](./contracts/http-api.md) y
[.specify/memory/constitution.md](../../.specify/memory/constitution.md).

`/speckit-analyze` es de solo lectura, pero el autor pidió corregir los hallazgos CRITICAL y HIGH.
Todos quedaron corregidos en los documentos: no se tocó código, no se hizo ningún commit y no se
ejecutaron los scripts de `.specify/scripts`. Los hallazgos MEDIUM y LOW quedan pendientes y se
detallan abajo.

Los identificadores de tareas de este informe son los **nuevos** de tasks.md (142 tareas). Para
corregir los hallazgos se agregaron 10 tareas, se eliminó una (la que actualizaba plan.md por el
frontend), se movieron cuatro a Foundational y se renumeró todo.

---

## Hallazgos

Prefijos: **C** constitución, **I** inconsistencia, **A** ambigüedad, **S** subespecificación,
**G** brecha de cobertura.

| ID | Categoría | Severidad | Ubicación | Resumen | Recomendación | Estado |
|---|---|---|---|---|---|---|
| C1 | Constitución (V y IX) | CRITICAL | tasks.md T104, T106, T112 y T116; plan.md (Autorización segura); research.md R5; contracts/http-api.md (403) | La tarea que exige el acceso en `services/reservations.py` dejaba responder 409 `active-reservation-exists`, en lugar de 403, a quien tenía una reserva activa y el acceso ya vencido. Contradice "sin acceso vigente → 403" | Validar el acceso sin excepciones. Acceso vigente = turno `ADMITTED` según la proyección (no terminado por compra confirmada ni por reserva vencida) y `access_expires_at > now()`. Sin acceso vigente, 403 con `reservation_url` si hay una reserva activa; con acceso vigente, FR-006 sigue igual | Corregido |
| C2 | Constitución (Flujo de trabajo) | CRITICAL | tasks.md, todas las fases | La constitución pide actualizar `/ai` y pasar la puerta de calidad al cerrar **cada** fase; solo había una tarea en Polish | `ai/README.md` se crea en Setup (T009) y cada fase tiene su tarea de cierre: T010, T048, T062, T080, T092, T098, T117 y T141 | Corregido |
| C3 | Constitución (II) | CRITICAL | plan.md (Constitution Check y Complexity Tracking); tasks.md T133 | El Principio II incluye la transición `ACTIVE → CANCELLED`, pero la spec deja la cancelación fuera de alcance y el plan no registraba la desviación | Desviación registrada en Complexity Tracking, con justificación y alternativa descartada; el README (T133) la declara. Si se quisiera cumplirla sin desviación, agregar la cancelación con `/speckit-specify` | Corregido (desviación registrada) |
| C4 | Constitución (III) | CRITICAL | tasks.md T029, T032, T040 y T045; plan.md; research.md R13 | El relé del outbox no reintentaba con esperas de 1, 2 y 4 s las fallas transitorias de SQS | `services/retry.py` (T029) y su prueba (T040) pasan a Foundational; el relé (T032) los usa, y T045 prueba el reintento | Corregido |
| C5 | Constitución (IV y puerta de calidad) | CRITICAL | tasks.md T028, T047 y T118 | La puerta de calidad de cada fase incluye la prueba del contrato OpenAPI, pero el exportador y la prueba estaban en Polish | El exportador (T028) y la prueba de igualdad del documento (T047) pasan a Foundational; cada cierre regenera el archivo; T118, en Polish, verifica que estén todas las rutas | Corregido |
| I1 | Inconsistencia | HIGH | plan.md (Contexto técnico, estructura); tasks.md T135–T140 | plan.md decía "Sin frontend" y tasks.md tiene un frontend Angular | plan.md incluye el frontend opcional en `frontend/`; se eliminó la tarea que lo actualizaba | Corregido |
| I2 | Inconsistencia | HIGH | spec.md FR-008, FR-019 y SC-004 | FR-008 exigía repetir "el mismo resultado"; con un estado incluido, repetir la solicitud podía mostrar como activa una reserva vencida (contra FR-019 y SC-004) | FR-008 devuelve la misma reserva, con sus asientos y su vencimiento; el estado actual se consulta aparte | Corregido |
| A1 | Ambigüedad (seguridad) | HIGH | spec.md FR-028; tasks.md T021 | No se definía qué pasa con un usuario que tiene los dos roles | FR-028: se trata como administrador (consulta todo, no aparta ni compra), como ya hacía T021 | Corregido |
| S1 | Subespecificación (seguridad) | HIGH | spec.md FR-033 y SC-010; tasks.md T102 | La spec no prohibía consultar el turno de otro, aunque T102 lo probaba | FR-033 lo prohíbe y SC-010 incluye los turnos | Corregido |
| S2 | Subespecificación (Principio IX) | HIGH | plan.md (análisis de capacidad); research.md R21 | El análisis de capacidad no cubría los servicios de pago, que el Principio IX nombra | Fila "Cobros en la pasarela" (~30/s; `MaximumConcurrency` 30 ≈ 100/s) y sección de límites de la pasarela en R21 | Corregido |
| G1 | Cobertura | HIGH | spec.md SC-009 y FR-026; tasks.md T026, T127, T130 y T133; plan.md; research.md R20; contracts/http-api.md | SC-009 no tenía verificación (el throttling de API Gateway no existe en local) y la 503 no llevaba `Retry-After` | 503 con `Retry-After` sin reintento dentro de la petición (T026, T127); `scripts/check_throttling.py` contra una etapa desplegada (T130); revisión de la plantilla SAM; el README explica cómo se verifica | Corregido |
| G2 | Cobertura | MEDIUM | spec.md FR-036; tasks.md (Notas) | No se define qué hace la sala cuando se venden los 40 000 asientos: FR-036 sigue admitiendo aficionados que no podrán apartar | `/speckit-clarify` (cerrar la sala, avisar a quienes esperan o mantener la fila por si se liberan asientos) y luego agregar las tareas a US5 | Pendiente |
| G3 | Cobertura | MEDIUM | spec.md SC-015; tasks.md T113, T115 y T142 | SC-015 (admisión en menos de 5 s) solo se verifica a mano, con el escenario 10 del quickstart | Agregar a `tests/integration/test_ticker.py` o a T102 una prueba con el bucle del ticker que mida el tiempo desde que se libera un lugar hasta la admisión | Pendiente |
| G4 | Cobertura | MEDIUM | spec.md FR-027; tasks.md T129 | El límite por aficionado existe solo en AWS (WAF), sin prueba automática ni equivalente local | Ya está en Complexity Tracking. Opcional: probarlo con `scripts/check_throttling.py` en la etapa desplegada | Pendiente |
| G5 | Cobertura | MEDIUM | spec.md SC-012; tasks.md T018 y T044 | Ninguna prueba verifica que todo tipo de rechazo incluya el siguiente paso | Prueba unitaria que recorra el catálogo de `app/problems.py` y exija un siguiente paso no vacío | Pendiente |
| G6 | Cobertura (Principio I) | MEDIUM | tasks.md T131 | La prueba de arquitectura no verifica que `services/` y `repositories/` eviten `datetime.now()` y `time.time()` para decidir vencimientos | Agregar esa regla a `tests/unit/test_architecture.py` (con una lista de excepciones explícita, como el log) | Pendiente |
| A2 | Ambigüedad (constitución) | MEDIUM | constitution.md (Principio III); plan.md (Constitution Check III) | No queda claro si PostgreSQL cuenta como "otro servicio" a reintentar. El plan responde 503 con `Retry-After`, sin reintentar dentro de la petición | Aclararlo con una enmienda PATCH de la constitución mediante `/speckit-constitution` | Pendiente |
| I3 | Inconsistencia | MEDIUM | spec.md FR-008 y FR-011; research.md (idempotencia) | La spec no pone límite a la repetición idempotente; el plan guarda las claves 24 h | Agregar a la spec, o a sus supuestos, la ventana de 24 h | Pendiente |
| G7 | Cobertura (Principio VI) | LOW | tasks.md T045 y T067 | La propagación del `correlation_id` se prueba por partes (atributo del evento y logs del consumidor), no de punta a punta | Una prueba que siga un mismo `correlation_id` desde el `POST` de compra hasta el log del consumidor | Pendiente |
| S3 | Subespecificación (Principio VII) | LOW | tasks.md T109 | `repositories/waiting_rooms.py` lee los valores por defecto de `Settings`; la configuración es responsabilidad del servicio | Pasar los valores por defecto como parámetros desde `services/waiting_room.py` | Pendiente |
| I4 | Inconsistencia (Principio IX) | LOW | tasks.md T112 y T113 | La redacción permitía bloquear filas de reservas desde la sala y no exigía que las respuestas no insinuaran entradas aseguradas | T112: no escribe en `reservations` ni bloquea asientos o reservas, y ninguna respuesta insinúa entradas aseguradas; T113: lee `reservations` sin bloquearlas | Corregido |

No se encontraron duplicaciones ni marcadores sin resolver (TODO, ???, `<placeholder>`).

---

## Cobertura de requisitos

Cada requisito tiene al menos una tarea. Se destacan FR-030 a FR-037 y SC-013 a SC-016.

### Requisitos funcionales

| Requisito | ¿Tiene tareas? | Tareas | Notas |
|---|---|---|---|
| FR-001 | Sí | T050, T051, T056–T058, T060, T061 | Apartar 1 a 4 asientos por zona, fila y número |
| FR-002 | Sí | T051, T060 | Todo o nada |
| FR-003 | Sí | T051, T060 | 300 s medidos en la base; constante en el servicio |
| FR-004 | Sí | T050, T056, T061, T082, T085 | Vencimiento en el recibo y en la consulta |
| FR-005 | Sí | T051, T057 | Disponibilidad calculada por tiempo |
| FR-006 | Sí | T052, T059, T060, T116 | Límite de 4 (reserva más entradas) |
| FR-007 | Sí | T012, T013, T054, T072, T124 | Restricciones de la base, prueba SC-001 y verificación tras la carga |
| FR-008 | Sí | T024, T053, T060 | Recibo inmutable |
| FR-009 | Sí | T065, T066, T073, T079 | Solo el dueño, con una reserva activa |
| FR-010 | Sí | T065, T073, T079 | 202 inmediato |
| FR-011 | Sí | T068, T073 | Misma clave en serie y en paralelo; dos pestañas |
| FR-012 | Sí | T066, T067, T073, T074 | |
| FR-013 | Sí | T066, T067, T073, T074 | Reembolso `APPROVED_AFTER_EXPIRY` |
| FR-014 | Sí | T066, T073 | |
| FR-015 | Sí | T066, T073 | La reserva sigue activa tras el rechazo |
| FR-016 | Sí | T029, T040, T064, T067, T074 | 1, 2 y 4 s; también en el relé (T032) |
| FR-017 | Sí | T078, T124, T126 | |
| FR-018 | Sí | T081, T082, T088–T091 | |
| FR-019 | Sí | T082, T086, T087, T093 | Estado proyectado en el SQL |
| FR-020 | Sí | T083, T084, T088 | |
| FR-021 | Sí | T083, T088, T089 | |
| FR-022 | Sí | T021, T055, T066 | |
| FR-023 | Sí | T093, T094, T096, T097 | |
| FR-024 | Sí | T057, T093 | |
| FR-025 | Sí | T094, T095, T096 | |
| FR-026 | Sí | T026, T114, T127–T130 | Throttling en SAM; 503 con `Retry-After` en local |
| FR-027 | Sí | T129 | Solo en AWS (WAF); ver G4 |
| FR-028 | Sí | T021, T041, T055, T084 | Doble rol tratado como administrador |
| FR-029 | Sí | T018, T044, T137 | Sin prueba del siguiente paso; ver G5 |
| **FR-030** | Sí | T101, T104, T112, T116 | Acceso exigido en el servicio de reservas, sin excepciones |
| **FR-031** | Sí | T103, T105, T107, T110, T113 | Capacidad configurable; nunca se supera |
| **FR-032** | Sí | T102, T103, T107, T110, T112 | Orden de llegada, un turno vigente, límite de 4 entradas |
| **FR-033** | Sí | T102, T111, T112, T114 | Estado, posición y turno solo del dueño |
| **FR-034** | Sí | T100, T104, T112, T116 | Plazo de 2 min sin depender del ticker |
| **FR-035** | Sí | T100, T102, T110, T113 | Motivos de fin; un pago rechazado no termina el turno |
| **FR-036** | Sí | T034, T113, T115, T102 | Ciclo de admisión en el ticker; ver G2 |
| **FR-037** | Sí | T102, T109, T114 | Resumen del administrador |

### Criterios de éxito

| Criterio | ¿Tiene tareas? | Tareas | Notas |
|---|---|---|---|
| SC-001 | Sí | T054, T121, T124 | 1 000 solicitudes por el mismo asiento, 1 éxito |
| SC-002 | Sí | T068, T069 | |
| SC-003 | Sí | T093 | |
| SC-004 | Sí | T082 | |
| SC-005 | Sí | T082, T085, T138 | `server_time` y cuenta regresiva con el reloj del servidor |
| SC-006 | Sí | T123, T125 | Carga a escala reducida |
| SC-007 | Sí | T123, T125 | |
| SC-008 | Sí | T066, T067, T123 | |
| SC-009 | Sí | T127–T130, T133 | Revisión de SAM y ráfaga contra una etapa desplegada |
| SC-010 | Sí | T055, T084, T102 | Incluye los turnos |
| SC-011 | Sí | T078, T124, T126 | |
| SC-012 | Sí | T018, T044 | Cobertura parcial; ver G5 |
| **SC-013** | Sí | T103, T104, T124 | Muestreo cada 50 ms en la prueba y cada 100 ms en la carga |
| **SC-014** | Sí | T102 | 10 aficionados, capacidad 3, varios ciclos |
| **SC-015** | Sí | T113, T115, T034, T142 | Solo verificación manual; ver G3 |
| **SC-016** | Sí | T100, T102, T123 | La posición nunca aumenta; perfil A de Locust |

---

## Cobertura de campos de data-model.md

Los 79 campos de las 11 tablas tienen una cita explícita `data-model.md` + `tabla.campo` en al menos
una tarea que los implementa. No hay citas sin resolver ni restricciones contradictorias.

| Tabla | Campos | Ubicación en data-model.md | Tareas que implementan | Notas |
|---|---|---|---|---|
| `matches` | 4 | líneas 39–42 | T011 | |
| `zones` | 4 | líneas 50–53 | T011 | |
| `seats` | 8 | líneas 59–66 | T012, T057, T072, T096 | |
| `waiting_rooms` | 5 | líneas 82–86 | T017, T107, T109 | |
| `turns` | 11 | líneas 97–107 | T107, T110 | |
| `reservations` | 8 | líneas 126–133 | T012, T056, T058, T072, T086, T096 | |
| `reservation_seats` | 3 | líneas 149–151 | T012, T056 | |
| `purchases` | 12 | líneas 161–172 | T013, T019, T070, T071, T087 | T070 limita `payment_token` a 3–64 caracteres en la API: es una restricción adicional y no contradice el modelo |
| `tickets` | 6 | líneas 186–191 | T013, T059, T072 | |
| `idempotency_keys` | 9 | líneas 202–210 | T014, T023, T024 | |
| `outbox` | 9 | líneas 226–234 | T014, T031 | |

---

## Principio IX: sala de espera virtual

Se revisaron todas las tareas de US5 (T099–T117) y las que tocan la sala desde otras fases (T034,
T105, T122, T123, T128 y T136). Ninguna contradice el Principio IX después de las correcciones. La
única contradicción encontrada, T116 (C1), quedó corregida, y la redacción de T112 y T113 se
precisó (I4).

| Regla del Principio IX | Tareas | Resultado |
|---|---|---|
| Capacidad configurable, 1 000 por defecto | T017, T105, T107, T108, T128 | Conforme |
| Quien excede la capacidad espera y no aparta | T103, T104, T116 | Conforme (antes, T116 tenía una excepción) |
| Acceso controlado, sin sobrecargar la API, la base ni los pagos | T113, T114 (`Retry-After`), T123; análisis de capacidad del plan y R21 | Conforme (S2 completó los pagos) |
| Estado y posición consultables | T100, T102, T111, T112, T114 | Conforme |
| Un solo acceso por usuario | T103, T107 (`UNIQUE` parcial), T112 | Conforme |
| Vigencia del acceso configurable | T105, T107, T113 | Conforme |
| Validación en el backend, en `services/`, dentro de la transacción de apartar | T112, T116 | Conforme |
| Límites ajustables sin tocar la lógica | T105, T108 | Conforme |
| Independiente de la reserva de 5 minutos | T104 (vencer el acceso no cambia la reserva), T112 (no escribe en `reservations`), T116 (la reserva no guarda referencia al turno) | Conforme |
| Ingresar no reserva ni garantiza entradas | T102 (ingresar no cambia asientos), T112 (ninguna respuesta lo insinúa) | Conforme |

---

## Alineación con la constitución

- **I a IX**: sin conflictos abiertos. C1 a C5 están corregidos; la desviación del Principio II
  (cancelación fuera de alcance) quedó registrada en Complexity Tracking, junto con el WAF.
- **Flujo de trabajo**: cada fase de tasks.md termina con su tarea de cierre: puerta de calidad,
  `contracts/openapi.json` regenerado, revisión de cumplimiento y registro en `ai/README.md`.
- **Pendiente de aclarar**: A2 (si PostgreSQL cuenta como "otro servicio" del Principio III).

## Tareas sin requisito

Ninguna. Las tareas de Setup, de cierre y de Polish que no citan un requisito responden a la
constitución (puerta de calidad, `/ai`, Principios IV y VII) o a los entregables del caso (SAM,
README, colección `api.http`, demos y frontend opcional).

## Métricas

| Métrica | Valor |
|---|---|
| Requisitos | 53 (37 FR y 16 SC) |
| Tareas | 142 (antes 133: 10 nuevas, 1 eliminada) |
| Cobertura (requisitos con al menos una tarea) | 100 % (53 de 53) |
| Campos de data-model.md con cita | 100 % (79 de 79) |
| Ambigüedades | 2 (A1 corregida, A2 pendiente) |
| Duplicaciones | 0 |
| Hallazgos CRITICAL | 5, todos corregidos |
| Hallazgos HIGH | 6, todos corregidos |
| Hallazgos MEDIUM | 7, pendientes |
| Hallazgos LOW | 3 (1 corregido, 2 pendientes) |

---

## Próximos pasos

1. **Agotamiento de entradas (G2)**: decidirlo con `/speckit-clarify` antes de implementar US5.
   Es el único hueco que cambia el comportamiento de la sala.
2. **Aclaración de la constitución (A2)**: enmienda PATCH con `/speckit-constitution`.
3. **MEDIUM restantes (G3, G4, G5, G6 e I3)**: se pueden resolver editando tasks.md y spec.md a
   mano, o durante la implementación de la historia correspondiente.
4. **Implementación**: sin hallazgos CRITICAL ni HIGH abiertos, se puede seguir con
   `/speckit-implement`, empezando por Setup y Foundational.
