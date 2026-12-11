# Investigación (Fase 0): Venta de entradas con sala de espera virtual

**Funcionalidad**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md) | **Fecha**: 2026-12-11

Cada decisión sigue el formato **Decisión / Justificación / Alternativas descartadas**. Todas las
incógnitas del Contexto técnico del plan quedan resueltas aquí. Las cifras de capacidad son
estimaciones de diseño que se validan con la prueba de carga a escala reducida (R20); el caso no
exige probarlas con carga real.

## Mapa del pedido a las decisiones

| Punto del pedido | Decisiones |
|---|---|
| 1. Componentes de la sala | R1 |
| 2. Persistencia de turnos y posición | R2, R3 |
| 3. Asignación de accesos y concurrencia | R4, R8 |
| 4. Autorización segura | R5 |
| 5. Turnos duplicados | R6 |
| 6. Vencimiento del acceso y liberación | R7, R8 |
| 7. Integración con apartar, reserva y compra | R9 a R13 |
| 8. Endpoints REST | R14 |
| 9. Escalabilidad y protección ante picos | R15 a R17 |
| 10. Observabilidad | R18 |
| 11. Pruebas y análisis de capacidad | R19 a R21 |
| Fundamentos del stack | R22 a R26 |

---

## A. Sala de espera

### R1. Componentes de la sala y sus responsabilidades

**Decisión**: la sala es un módulo más del mismo backend, no un servicio aparte. Se reparte en las
capas del Principio VII:

| Componente | Capa | Responsabilidad |
|---|---|---|
| `routers/turns.py` | HTTP | Ingresar (`POST`), consultar el estado propio (`GET`) y listar para el administrador; validación con Pydantic, códigos, `Location` y `Retry-After`. |
| `services/waiting_room.py` | Negocio | Ingreso idempotente, proyección del estado y la posición, cálculo de `Retry-After`, ciclo de admisión y verificación del acceso (la invoca el servicio de reservas). |
| `repositories/turns.py` y `repositories/waiting_rooms.py` | SQL | Consultas parametrizadas, bloqueos y transiciones condicionales. |
| Ciclo de admisión | Ticker (R8) | Una vez por segundo: termina los turnos cuya ocupación acabó y admite a los siguientes. |
| Verificación del acceso | `services/reservations.py` | Bloquea el turno vigente dentro de la transacción que crea la reserva (R5). |
| Configuración | `config.py` + `waiting_rooms` | Capacidad y vigencia por partido; intervalos de consulta por variable de entorno. |

**Justificación**: la sala comparte la base, la autenticación, la idempotencia y la observabilidad
con el resto del flujo. Separarla obligaría a validar el acceso con una llamada de red, que no puede
ser atómica con la reserva (Principio IX). En un mismo código base el autor puede explicar todo en
la entrevista.

**Alternativas descartadas**:

- Microservicio propio de sala, con su base o caché: dos despliegues y la validación del acceso
  deja de ser transaccional.
- Sala en el borde (CloudFront con Lambda@Edge o CloudFront Functions): absorbe tráfico antes de la
  región, pero no puede consultar PostgreSQL y no se puede demostrar en local.
- Solución gestionada (Virtual Waiting Room on AWS) o SaaS (Queue-it): ver R2.

### R2. Dónde se persisten los turnos

**Decisión**: en la misma base PostgreSQL que el inventario: tabla `waiting_rooms` (una fila por
partido, con capacidad, vigencia del acceso y marca de admisión) y tabla `turns` (un turno por
aficionado e ingreso). Sin Redis ni otro almacén.

**Justificación**:

- El Principio IX exige validar el acceso en la misma transacción que crea la reserva. Con el turno
  en PostgreSQL, apartar bloquea el turno y los asientos en una sola transacción. Con el turno en
  otro almacén, un acceso podría vencer entre la comprobación y el commit.
- El análisis de capacidad (R21) estima unas 7 500 operaciones por segundo en el pico, casi todas
  lecturas por clave primaria o inserciones pequeñas, y unas 1,6 vCPU de base de datos. PostgreSQL
  alcanza con margen: no se demuestra la necesidad de otro almacén, que es la condición para
  agregarlo.
- Una sola fuente de verdad: nada que reconciliar entre almacenes y nada más que levantar en
  `docker compose`.

**Alternativas descartadas**:

| Alternativa | Ventaja | Por qué se descarta |
|---|---|---|
| ElastiCache Redis (sorted sets, `INCR`, `ZRANK`) | Más de 100 000 operaciones/s; posición en O(log n) | VPC, costo y operación adicionales; segundo origen de verdad; la validación del acceso no puede ser atómica con la reserva. La carga estimada no lo requiere. |
| DynamoDB | Serverless, escala horizontal | Un contador por partido es una clave caliente (~1 000 escrituras/s por partición), habría que fragmentarlo; sin transacción conjunta con PostgreSQL. |
| SQS FIFO como fila | Ya está en el stack | No puede dar la posición de un usuario, la deduplicación dura solo 5 minutos y no hay control del orden por usuario. |
| Virtual Waiting Room on AWS o Queue-it | Probadas a gran escala | CloudFront, DynamoDB, ElastiCache y Step Functions, o un SaaS: desproporcionado, no se puede demostrar en local y tendría que justificarse en Complexity Tracking. |

**Cuándo reconsiderar**: si en la prueba escalada la base supera el 60 % de CPU sostenida, o el p95
del estado del turno supera los 300 ms:

1. Primero, enviar las consultas de posición a una réplica de lectura (toleran segundos de atraso).
2. Después, emitir un ticket de espera firmado, que permite calcular la posición sin leer la base.
3. Recién al final, ElastiCache.

### R3. Cálculo de la posición sin recorrer la fila

**Decisión**: cada turno recibe un `queue_number` de una **secuencia global** de PostgreSQL al
ingresar. Cada sala guarda `admitted_watermark`, el mayor número admitido. La posición de un turno
en espera es `max(1, queue_number − admitted_watermark)`: una lectura por clave primaria, O(1).

**Justificación**:

- `nextval()` no toma bloqueos de fila ni espera al commit: soporta miles de ingresos por segundo.
- La admisión respeta el orden de `queue_number`, así que todos los números menores que la marca ya
  fueron admitidos. La posición es exacta salvo por huecos de la secuencia, que aparecen cuando una
  transacción se revierte. Los huecos solo **sobreestiman** la posición y nunca la hacen crecer,
  porque la marca solo avanza (SC-016).
- `max(1, …)` cubre una carrera: un ingreso que obtuvo su número antes que otro pero hizo commit
  después puede quedar por debajo de la marca. Se muestra en la posición 1 y entra en el siguiente
  ciclo, porque la admisión elige por menor número. Por eso un turno "existe en la fila" desde su
  commit, y así se define "orden de llegada" (FR-032, CHK004).

**Alternativas descartadas**:

- `COUNT(*)` de los turnos en espera con número menor: exacto, pero recorre hasta 199 000 entradas
  de índice en cada consulta; con unas 4 100 consultas por segundo es inviable.
- Contador por partido en una fila (`UPDATE … SET next = next + 1`): sin huecos, pero el bloqueo
  dura hasta el commit y limita el ingreso a unos 300 a 500 por segundo.
- Una secuencia por partido: exacta aunque se vendan varios partidos a la vez, pero exige DDL
  dinámico al crear cada partido. Con un partido en venta la secuencia global ya es exacta, y varios
  partidos simultáneos son un caso hipotético (Principio VII). Queda como siguiente paso.

### R4. Asignación de accesos y control de concurrencia

**Decisión**: un **ciclo de admisión** por partido, una vez por segundo, en una transacción que
bloquea la fila de la sala (`SELECT … FROM waiting_rooms WHERE match_id = … FOR UPDATE`):

1. Termina los turnos admitidos cuya ocupación acabó, calculado con `now()`:
   - acceso vencido sin reserva → `ACCESS_EXPIRED`;
   - reserva confirmada → `PURCHASED`;
   - reserva vencida → `RESERVATION_EXPIRED`.
2. Cuenta los turnos que siguen admitidos (`occupied`).
3. Admite por orden de `queue_number` los `capacity − occupied` primeros en espera y les fija
   `access_expires_at = now() + access_ttl_seconds`.
4. Avanza `admitted_watermark` y hace commit.

**Justificación**:

- **Solo el ciclo de admisión aumenta la ocupación.** Apartar convierte un acceso en una reserva sin
  cambiar la ocupación, y las demás operaciones solo la reducen. Al serializar las admisiones con el
  bloqueo de la sala, la capacidad nunca se supera, aunque haya dos instancias del ciclo a la vez
  (FR-031, SC-013).
- La ocupación depende del tiempo y solo puede bajar sola. Un ciclo atrasado demora admisiones,
  pero nunca supera la capacidad.
- Los ingresos no tocan la fila de la sala (solo insertan turnos): unos 3 000 ingresos por segundo
  no compiten con la admisión.
- El ciclo trabaja sobre los admitidos (como mucho la capacidad) y sobre los primeros en espera por
  índice, así que es barato aunque haya 199 000 esperando.
- No se usa `SKIP LOCKED` al elegir los turnos en espera: nadie más los bloquea, y saltarlos
  rompería el orden de llegada (SC-014).

**Alternativas descartadas**:

- Admitir en línea al ingresar, si hay lugar: obliga a bloquear la sala en la ruta de 3 000
  ingresos por segundo.
- Bloqueo consultivo (`pg_advisory_xact_lock`): equivalente, pero menos visible; la fila de la sala
  ya existe y guarda la configuración.
- Contador `admitted_count` con `CHECK (admitted_count <= capacity)`: restricción declarativa, pero
  terminar turnos por tiempo obliga a reconciliar el contador en cada ciclo o a bloquear la sala al
  ingresar. El bloqueo de la sala más las pruebas de concurrencia dan la misma garantía sin ese
  costo.

### R5. Autorización segura y validación en el backend

**Decisión**: el acceso se valida en `services/reservations.py`, **dentro de la transacción que
crea la reserva**, antes de tocar los asientos:

1. Bloquea el turno vigente del aficionado (`SELECT … FOR UPDATE`), buscándolo por `match_id` y el
   `sub` del JWT.
2. Exige que el turno siga `ADMITTED` según la proyección (no terminado por una compra confirmada
   ni por una reserva vencida) y `access_expires_at > now()`.
3. Sin acceso vigente responde **403 `waiting-room-access-required`** con el estado del turno, la
   posición, la URL del turno y, si tiene una reserva activa, su URL. No crea la reserva. El 403
   se aplica aunque el aficionado tenga una reserva activa (Principios V y IX).
4. Con el acceso vigente siguen las reglas de FR-006: si ya tiene una reserva activa, 409
   `active-reservation-exists`.

El cliente no envía ningún token de acceso: la identidad sale del JWT ya validado (firma, `exp`,
`iss`, `aud`), así que no hay nada que falsificar ni transferir.

**Justificación**:

- Cumple el Principio IX (validación en el backend, en `services/`, contra el turno persistido y en
  la misma transacción) y el Principio V, que define 403 como "sin acceso vigente". Con esto queda
  resuelto CHK024.
- Bloquear el turno serializa las dos pestañas de un mismo aficionado: la segunda encuentra la
  reserva activa de la primera y recibe 409 (FR-006); el índice `UNIQUE` parcial de reservas es
  la garantía final.
- Sin un turno admitido no hay forma de llegar a los asientos: el cliente no puede saltarse la fila.

**Alternativas descartadas**:

- Token de acceso firmado (JWT de la sala) validado sin consultar la base: rápido, pero no se puede
  revocar, se puede reutilizar hasta que vence y no es atómico con la reserva.
- Authorizer de API Gateway que consulta el acceso: un salto más y tampoco es atómico.
- Validación solo en el frontend: prohibida por el Principio IX.

### R6. Cómo se evitan los turnos duplicados

**Decisión**: tres capas.

1. Índice **`UNIQUE` parcial `turns (match_id, user_id) WHERE state IN ('WAITING','ADMITTED')`**.
2. La **`Idempotency-Key`** obligatoria del Principio III, guardada por `(user_id, key)`.
3. Este algoritmo de ingreso, en una transacción:
   1. Si la clave ya existe, devuelve la respuesta guardada.
   2. Si hay un turno vigente, primero lo termina en forma diferida si su ocupación ya terminó por
      tiempo. Si sigue vigente, responde 200 con `Location` hacia ese turno.
   3. Si el aficionado ya tiene 4 entradas en el partido, responde 409 `ticket-limit-reached`
      (FR-032).
   4. Inserta el turno. Si el índice detecta un duplicado concurrente, revierte, relee el turno y
      responde 200 con él.

**Justificación**: el índice es la garantía final aunque falle cualquier otra capa (Principio IX).
La clave cubre los reintentos de la misma petición, y el algoritmo cubre las dos pestañas con claves
distintas (CHK016). Terminar el turno en forma diferida evita que un acceso vencido, que el ticker
todavía no procesó, impida volver a la fila.

**Alternativas descartadas**:

- Solo la clave de idempotencia: dos pestañas usan claves distintas y crearían dos turnos.
- `INSERT … ON CONFLICT DO NOTHING` como primer paso: consume un número de la secuencia en cada
  repetición, con huecos frecuentes; se prefiere consultar primero.

### R7. Vencimiento del acceso y liberación del lugar

**Decisión**:

- `access_expires_at` se calcula con `now()` al admitir, con una duración configurable por sala de
  **120 s** por defecto (FR-034).
- La **ocupación se deriva del tiempo**: un turno admitido ocupa lugar mientras su acceso no venció
  y no tiene reserva, o mientras su reserva siga activa y no vencida.
- Ningún lugar queda ocupado más de 120 s + 300 s.
- Lo que **no depende de ningún proceso periódico**:
  - Apartar con el acceso vencido se rechaza, porque se compara con `now()` en la transacción.
  - Toda lectura proyecta el estado: un turno con el acceso vencido se muestra como `ENDED`, nunca
    como `ADMITTED` (CHK018).
- Lo que **sí depende del ticker** es solo la vitalidad: liberar el lugar y admitir al siguiente.
  Si el ticker se detiene, nadie nuevo entra, pero tampoco se viola ninguna regla. La alarma de
  admisión detenida (R18) cubre ese caso (CHK006).

**Justificación**: replica para la sala el patrón que el Principio II exige para las reservas. Las
transiciones son condicionales (`UPDATE … WHERE state = 'ADMITTED' AND …`), así que el ciclo es
idempotente y seguro en paralelo.

**Alternativas descartadas**:

- Un TTL en otro almacén (Redis `EXPIRE`): descartado en R2.
- Un latido del cliente para conservar el turno: reduce los lugares que se desperdician por
  abandono, pero suma escrituras por usuario y no está en la spec. Queda como mejora.

### R8. Cómo se ejecuta el ciclo de admisión y el resto del mantenimiento

**Decisión**: una sola Lambda de mantenimiento (**ticker**), programada cada minuto con una regla
de EventBridge en SAM. Tiene concurrencia reservada de 1 y la regla no reintenta. Ejecuta un bucle
de 1 s durante unos 55 s y en cada vuelta corre, en transacciones separadas:

1. El ciclo de admisión de cada sala (R4).
2. La persistencia de reservas vencidas y la liberación de sus asientos.
3. La persistencia de compras vencidas, más la conciliación de los cobros inciertos (R12).
4. El relé del outbox (R13).

Cada 60 s, además, borra las claves de idempotencia vencidas. En local, el mismo código corre como
un proceso en bucle dentro de `docker compose`.

**Justificación**: SC-015 pide admitir al siguiente en menos de 5 s, y EventBridge tiene una
resolución mínima de 1 minuto. Un bucle de 1 s dentro de una invocación programada cumple ese plazo
con un solo recurso nuevo. Cada paso es idempotente y seguro en paralelo, así que un solapamiento
entre invocaciones no rompe nada.

**Alternativas descartadas**:

- Programación cada minuto sin bucle: un lugar libre podría esperar 60 s (incumple SC-015).
- Step Functions Express con `Wait` de 1 s: más infraestructura y costo por transición.
- Una cola SQS con retraso que se reprograma a sí misma: los duplicados multiplican los ciclos.
- Un worker siempre encendido en ECS o Fargate: otro servicio de cómputo, con costo fijo.
- `pg_cron` con PL/pgSQL: lleva reglas de negocio a la base (contra el Principio VII) y no puede
  publicar en SQS.

---

## B. Integración con apartar, reserva y compra

### R9. Bloqueo de asientos al apartar

**Decisión**: bloqueo pesimista con **`SELECT … FOR UPDATE NOWAIT`** de los asientos pedidos, de 1
a 4 identificados por zona, fila y número, **en orden de `seats.id`**, dentro de la transacción de
apartar. La transacción completa hace, en orden:

1. Inserta la clave de idempotencia.
2. Verifica el acceso (R5).
3. Vence en forma diferida la reserva activa ya vencida del propio aficionado.
4. Comprueba el tope: entradas compradas + asientos pedidos ≤ 4 (FR-006).
5. Bloquea los asientos.
6. Comprueba que estén disponibles, es decir `AVAILABLE`, o `HELD` con `hold_expires_at <= now()`.
7. Inserta la reserva con `expires_at = now() + 300 s`.
8. Marca los asientos `HELD` y vincula la reserva al turno.

Si algún asiento está bloqueado por otra transacción o no está disponible, todo se revierte y la
respuesta es **409 `seat-unavailable`** con la lista de asientos no disponibles (FR-002).

**Justificación**:

- Es la opción del caso técnico "bloquear la fila mientras se actualiza". La constitución exige
  `FOR UPDATE` en orden determinista (Principio I).
- `NOWAIT` responde en milisegundos bajo contención: con 1 000 aficionados por el mismo asiento,
  uno gana y 999 reciben 409 de inmediato, sin una fila de 1 000 transacciones esperando (SC-001,
  SC-006).
- El orden por `id` evita interbloqueos entre pedidos de varios asientos.
- La reserva queda en una tabla que no referencia a la sala: la sala no modifica la reserva
  (Principio IX).

**Alternativas descartadas**:

- `FOR UPDATE` con espera: serializa a todos los que piden el mismo asiento, y el último esperaría
  segundos.
- `SKIP LOCKED`: sirve para asignar cualquier asiento libre (zona y cantidad), no para asientos
  específicos.
- Columna `version` (bloqueo optimista): con alta contención, casi todos los intentos se descartan
  y vuelven a intentarse, y para que la operación sea de todo o nada habría que verificar la versión
  de varias filas. La restricción `UNIQUE` de `tickets` sigue siendo la garantía final.

### R10. Respuestas de creación como recibos inmutables

**Decisión**: los `POST` que crean recursos (turno, reserva, compra) devuelven un **recibo**:

- El código, `Location` y un cuerpo con datos que no cambian: identificadores, número de turno,
  asientos, monto, `created_at` y, en la reserva, `expires_at`.
- El recibo **no incluye estados que dependen del tiempo**. El estado actual y `server_time` se
  obtienen con `GET` sobre `Location`.
- La repetición idempotente devuelve el recibo guardado tal cual.

**Justificación**:

- Resuelve el conflicto entre FR-008 y FR-019 (CHK007) sin modificar ningún principio. El
  Principio III exige devolver la respuesta guardada, y el Principio II prohíbe devolver `ACTIVE`
  para una reserva vencida. Con recibos inmutables se cumplen los dos al pie de la letra.
- El recibo de la reserva incluye `expires_at`, que el Principio II exige. Omite `server_time`, que
  es solo DEBERÍA, porque guardado quedaría desactualizado; el cliente lo obtiene con `GET` o del
  encabezado `Date`.
- "El mismo resultado" de FR-008 queda definido como el mismo código, el mismo `Location` y el
  mismo recibo (CHK008).
- Solo se guardan los éxitos. Un rechazo de negocio revierte la transacción entera, sin efectos,
  así que repetirlo con la misma clave vuelve a intentar la operación (CHK013).

**Alternativas descartadas**:

- Rehacer el cuerpo con el estado actual al repetir: contradice el Principio III.
- Guardar el cuerpo y recalcular el estado al repetir: modifica la respuesta guardada; mismo
  problema.

### R11. Compra desde dos pestañas con claves distintas

**Decisión**: índice `UNIQUE` parcial `purchases (reservation_id) WHERE status <> 'REJECTED'`. La
segunda confirmación responde **409 `purchase-already-exists`** con la URL de la compra existente
en el campo de extensión `purchase_url` de Problem Details.

**Justificación**: FR-011 permite como máximo una compra no rechazada por reserva, y el
Principio IV usa 409 para un conflicto con el estado actual. Con esto queda resuelto CHK002.

**Alternativas descartadas**:

- Responder 200 con la compra existente: mezcla dos operaciones bajo una misma respuesta.
- Serializar con un bloqueo, sin índice: no hay garantía declarativa.

### R12. Compra asíncrona, reintentos, DLQ y reembolsos

**Decisión**:

1. `POST …/purchases` bloquea la reserva y exige que sea del aficionado, esté `ACTIVE`, tenga
   `expires_at > now()` y no tenga otra compra no rechazada. Inserta la compra `PENDING` y la fila
   de outbox `purchase.requested` en la misma transacción, y responde **202**.
2. El ticker publica el evento en la cola **`payments`**, que tiene su DLQ (R13).
3. El consumidor (Lambda con lotes de 1, `MaximumConcurrency` 30 y `ReportBatchItemFailures`)
   procesa cada mensaje en tres pasos, sin red dentro de ninguna transacción:
   1. Lee la compra en una transacción corta y marca `payment_attempted`. Si ya no está `PENDING`,
      termina sin hacer nada (idempotencia por transición condicional).
   2. Cobra en la pasarela con clave de idempotencia igual al `purchase_id`. Los timeouts, errores
      de conexión y 5xx se reintentan con esperas de **1, 2 y 4 s**, con un máximo de 3 reintentos.
      Los rechazos no se reintentan.
   3. Aplica el resultado en una transacción que bloquea la reserva, la compra y los asientos:
      - Aprobado y con la reserva vigente: compra y reserva `CONFIRMED`, entradas insertadas y
        asientos `SOLD`.
      - Aprobado pero con la reserva vencida: compra `EXPIRED`, `refund_status = PENDING` y outbox
        `refund.requested`.
      - Rechazado: compra `REJECTED`, y la reserva sigue `ACTIVE` (FR-015).
   - Si se agotan los reintentos, el mensaje falla, SQS lo reentrega y al llegar a
     `maxReceiveCount` (3) va a la **DLQ**, con alarma.
4. **Reembolso**: lo procesa el mismo consumidor, con clave `refund:{purchase_id}` (idempotente,
   CHK014). Si tiene éxito, `refund_status` pasa a `REFUNDED`. Si se agotan los reintentos, el
   mensaje va a la DLQ con alarma; `refund_status` sigue `PENDING` y el aficionado lo ve
   (CHK020, CHK021).
5. **Conciliación**: si el ticker vence una compra `PENDING` con `payment_attempted = true`, emite
   `refund.requested`, porque no se sabe si el cobro se hizo. Revertir un cobro que no existe no
   tiene efecto.

**Justificación**:

- Cumple FR-010, FR-013, FR-016 y FR-017, y los Principios I y III.
- La cola absorbe el pico de compras, y `MaximumConcurrency` protege a la base y a la pasarela.
- Usar el `purchase_id` como clave de la pasarela garantiza un solo cobro aunque haya reentregas
  (SC-002).
- Con lotes de 1, el peor caso por mensaje (4 intentos de 2 s más esperas de 7 s, unos 15 s) cabe
  en el timeout de 30 s, y el `VisibilityTimeout` de 180 s es 6 veces el timeout (Principio III).
- Una sola cola con eventos tipados evita duplicar infraestructura; `ReportBatchItemFailures` aísla
  las fallas.

**Alternativas descartadas**:

- Cobrar dentro del `POST`: la latencia de la pasarela pasa a la respuesta, se retienen conexiones
  en el pico y, dentro de la transacción, se viola el Principio I.
- Step Functions: más infraestructura para un flujo de dos pasos.
- Una cola por tipo de evento: más recursos sin beneficio con el volumen de reembolsos esperado.
- Lotes de 10: el peor caso del lote (unos 150 s) obligaría a un `VisibilityTimeout` de 15 minutos,
  más que la vida de la reserva.

### R13. Relé del outbox

**Decisión**: el relé trabaja en tres transacciones separadas:

1. **Reclama** hasta 100 filas sin enviar con `FOR UPDATE SKIP LOCKED`, marca
   `claimed_until = now() + 30 s` y hace commit.
2. **Envía** con `SendMessageBatch` (10 por llamada), sin transacción abierta.
3. **Marca** como enviadas las filas que SQS confirmó.

Si el proceso cae entre el envío y la marca, las filas se reenvían cuando vence el reclamo. La
entrega es al menos una vez, y el consumidor es idempotente.

Las fallas transitorias de SQS (timeout, conexión, 5xx, throttling) se reintentan dentro del paso
con esperas de 1, 2 y 4 s y un máximo de 3 reintentos (Principio III). Si se agotan, las filas
quedan sin marcar y se vuelven a reclamar cuando vence `claimed_until`; la alarma de
`OutboxOldestAgeSeconds` avisa si el atraso supera los 30 s.

**Justificación**: cumple el Principio III (outbox) y el Principio I (ninguna llamada de red con una
transacción abierta). Agrega 1 s de latencia o menos, compatible con SC-008 (30 s). Con unas 30
compras por segundo, 100 filas por ciclo dan holgura.

**Alternativas descartadas**:

- Enviar justo después del commit desde la petición: suma una llamada de red a cada `POST` y crea
  dos caminos de publicación.
- Extensión `aws_lambda` de RDS disparada por trigger: no existe en local.
- Captura de cambios (Debezium o DMS): desproporcionado.

---

## C. API

### R14. Diseño de recursos, códigos y errores

**Decisión**: rutas bajo `/v1`, con sustantivos en plural y anidadas cuando hay pertenencia
(contrato completo en [contracts/http-api.md](./contracts/http-api.md)):

- **Sala**: `POST /v1/matches/{matchId}/turns` crea el turno o devuelve el vigente;
  `GET /v1/matches/{matchId}/turns/{turnId}` da el estado; `GET /v1/matches/{matchId}/turns` es el
  listado con resumen para el administrador.
- **Reservas**: `POST /v1/matches/{matchId}/reservations` crea la reserva; `GET
  /v1/reservations/{id}` la consulta y `GET /v1/reservations` las lista.
- **Compras**: `POST /v1/reservations/{id}/purchases` crea la compra; `GET /v1/purchases/{id}` la
  consulta y `GET /v1/purchases` las lista.
- **Salud**: `GET /v1/health`.
- **Códigos**:
  - 201 con `Location` para crear una reserva o un turno nuevo.
  - 200 con `Location` cuando el turno ya existía.
  - 202 con `Location` para la compra.
  - 401 con `WWW-Authenticate: Bearer`.
  - 403 para rol, dueño o falta de acceso vigente.
  - 404, 409, 422, 429 con `Retry-After`, 500 genérico con `correlation_id`, y 503.
  - Todos los errores con Problem Details y un `type` propio de cada caso.
- **Paginación por cursor**: el cursor es opaco y codifica `(created_at, id)` o `queue_number`.

**Justificación**: sigue los Principios IV y V y los lineamientos del caso. Un recurso ajeno
responde 403 y uno inexistente 404, como dice la spec ("rechaza por falta de permiso"). Los
identificadores son UUID aleatorios, así que revelar que un recurso existe no permite enumerar
recursos (CHK028).

**Alternativas descartadas**:

- Subrecurso único `/v1/matches/{id}/waiting-room`: más legible para el resumen, pero rompe la
  regla de sustantivos en plural del Principio IV. El resumen va como campo del listado de turnos.
- Responder 404 a los recursos ajenos: oculta su existencia, pero contradice la spec. Con UUID
  aleatorios no hace falta.

---

## D. Escalabilidad y protección ante picos

### R15. Protección en capas

**Decisión**: protección en capas, de afuera hacia adentro.

1. **AWS WAF** con una regla basada en tasa por usuario, agregada por el encabezado
   `Authorization` (300 peticiones cada 5 minutos), y otra por IP (2 000 cada 5 minutos) para el
   tráfico anónimo. Cubre FR-027 y da el umbral que CHK034 pedía. Va en Complexity Tracking.
2. **Throttling de API Gateway** por etapa y por ruta (tabla en R21). Para poder limitar por ruta,
   SAM declara un evento por operación en lugar de un único `{proxy+}`. Una `GatewayResponse`
   convierte el 429 en Problem Details con `Retry-After`, así que el exceso recibe un rechazo
   inmediato (FR-026, SC-009).
3. **La sala**: solo la capacidad configurada llega a apartar.
4. **`Retry-After` adaptativo** en el estado del turno: 3 s hasta la posición 1 000, 15 s hasta la
   10 000 y 60 s más allá. Así, 199 000 usuarios en espera generan unas 4 100 consultas por segundo
   en lugar de 66 000 consultando cada 3 s.
5. **Lambda**: concurrencia reservada para la API (400), que acota las conexiones, y concurrencia
   aprovisionada configurable para la apertura de la venta, contra el arranque en frío.
6. **RDS Proxy** y timeouts (R17).
7. **SQS** con `MaximumConcurrency` como amortiguador del pago.
8. **PostgreSQL**: las restricciones son la garantía final.

**Justificación**: cada capa descarta lo que la siguiente no puede absorber, y ninguna depende de la
buena conducta del cliente. Un usuario que ignora `Retry-After` queda limitado por WAF a 1 petición
por segundo en promedio.

**Alternativas descartadas**:

- Limitador por usuario en la aplicación con contadores en PostgreSQL: una escritura extra por
  petición, con unas 7 500 por segundo en el pico.
- Limitador en Redis: infraestructura adicional (R2).
- Planes de uso de API Gateway: limitan por clave de API, no por usuario.
- En local, WAF no existe y FR-027 no se aplica; queda documentado en el README.

### R16. Tipo de API Gateway

**Decisión**: **REST API** (`AWS::Serverless::Api`).

**Justificación**: el Principio VI exige `Tracing: Active` en API Gateway, y solo la REST API admite
X-Ray. También es la que admite WAF, throttling por método y `GatewayResponses` personalizadas.

**Alternativas descartadas**: HTTP API es más barata y tiene un authorizer JWT nativo, pero no
admite X-Ray ni WAF.

### R17. Conexiones a PostgreSQL y timeouts

**Decisión**:

- `psycopg_pool` con 1 a 2 conexiones por contenedor, creado fuera del handler, contra
  **RDS Proxy**, con las credenciales en Secrets Manager.
- Timeouts por transacción con `SET LOCAL`:

| Timeout | API | Procesos en segundo plano |
|---|---|---|
| `statement_timeout` | 2 s | 10 s |
| `lock_timeout` | 500 ms | 500 ms |

- `idle_in_transaction_session_timeout` de 5 s en el parámetro de la base.
- Timeout de conexión de 3 s.
- Timeouts de Lambda: 10 s para la API, 30 s para el consumidor y 70 s para el ticker.

**Justificación**: Lambda atiende una petición a la vez por contenedor, así que una conexión basta.
RDS Proxy multiplexa los cientos de contenedores en pocas conexiones reales. `SET LOCAL` evita el
*pinning* de RDS Proxy, que aparece con `SET` de sesión. Los timeouts cortos liberan recursos en
lugar de acumular peticiones durante el pico.

**Alternativas descartadas**: conexión directa sin proxy (cientos de contenedores agotan
`max_connections`) y un pool grande por contenedor (desperdicia conexiones, porque cada contenedor
atiende una petición a la vez).

---

## E. Observabilidad

### R18. Métricas, trazas y alarmas

**Decisión**: Powertools for AWS Lambda.

- **Logger**: JSON con `correlation_id` y, como identificadores opacos, `turn_id`,
  `reservation_id`, `purchase_id` y `user_id` (el `sub`). Nunca `payment_token`, tokens ni
  `Authorization`.
- **Metrics** (formato EMF, sin llamadas a `PutMetricData`):

| Grupo | Métricas |
|---|---|
| Sala | `TurnsJoined`, `TurnsJoinDuplicate`, `TurnsWaiting`, `TurnsAdmitted`, `RoomCapacity`, `AdmissionsPerCycle`, `AccessExpiredUnused`, `TurnsEnded` (dimensión `reason`), `WaitTimeSeconds`, `AccessDenied403`, `AdmissionCycleDurationMs`, `AdmissionLastSuccessAge` |
| Reservas | `ReservationsCreated`, `ReservationsExpired`, `ReservationsConfirmed`, `SeatConflicts409`, `HoldLatencyMs` |
| Compras | `PurchasesRequested`, `PurchasesConfirmed`, `PurchasesRejected`, `PurchasesExpired`, `RefundsRequested`, `RefundsCompleted`, `PaymentRetries`, `PaymentLatencyMs` |
| Outbox | `OutboxBacklog`, `OutboxOldestAgeSeconds` |

  Las métricas nativas de SQS (`ApproximateNumberOfMessagesVisible` y
  `ApproximateAgeOfOldestMessage`) cubren la cola y la DLQ.
- **Tracer**: X-Ray activo en las Lambdas y en la REST API; desactivable en local por variable de
  entorno.
- **Alarmas en SAM**:
  - DLQ con mensajes (> 0).
  - **Admisión detenida**: `TurnsWaiting > 0` y `TurnsAdmitted < RoomCapacity` y
    `AdmissionsPerCycle = 0` durante 60 s, con matemática de métricas. Respaldo:
    `AdmissionLastSuccessAge > 60 s`.
  - `OutboxOldestAgeSeconds > 30 s`.
  - Errores 5xx de la API por encima del 1 % (SC-009).
- **`correlation_id`**: viaja de la petición al outbox, de ahí a los atributos del mensaje SQS y
  llega a los logs del consumidor.

**Justificación**: cumple el Principio VI y lo que agrega el Principio IX. EMF no suma latencia ni
llamadas de red. La alarma de admisión detenida detecta la falla que, para el usuario, parece una
caída total del servicio (CHK006).

**Alternativas descartadas**: OpenTelemetry con un collector (más piezas; Powertools es lo que
recomienda el caso) y `PutMetricData` síncrono (agrega latencia y costo por llamada).

---

## F. Pruebas y capacidad

### R19. Estrategia de pruebas

**Decisión**: `pytest` contra el PostgreSQL 16 de `docker compose`, sin mocks de la base
(Principio VIII). Los mocks se usan solo para la pasarela de pago y en pruebas unitarias.

| Tipo | Qué demuestra | Cómo |
|---|---|---|
| Unitarias | Política de reintentos (esperas de 1, 2 y 4 s y corte en el máximo), cálculo de la posición y de `Retry-After`, proyección de estados, huella de idempotencia | Sin base de datos; reloj de espera inyectado |
| Concurrencia | 1 000 aficionados por el mismo asiento: 1 éxito y 999 respuestas 409; dos confirmaciones simultáneas: un cobro y un juego de entradas; con capacidad N y M > N ingresos simultáneos: N admitidos; admisiones y fines de turno concurrentes nunca superan N; el mismo usuario ingresando en paralelo: un solo turno | Hilos con conexiones separadas y una barrera de arranque; verificación final en la base |
| Idempotencia | Misma clave en serie y en paralelo: un recurso y el mismo recibo; misma clave con otro cuerpo: 422; mensaje SQS procesado dos veces: un efecto | Contra la API y el consumidor |
| Vencimiento | Reserva y acceso vencidos con el ticker detenido: estado `EXPIRED` o `ENDED`, asientos disponibles, apartar responde 403 y comprar 409 | Se cambian `expires_at` y `access_expires_at` en la base, sin simular el reloj |
| Resiliencia | Pasarela con fallas transitorias: reintentos y luego éxito; reintentos agotados: reentrega y DLQ en ElasticMQ; relé caído: publicación posterior; base caída: health 503; reembolso que falla | Simulador con `tok_flaky` y `tok_timeout`; servicios detenidos con docker compose |
| Seguridad | Sin token, con firma inválida, `alg=none`, `iss` o `aud` incorrectos o token vencido: 401 con `WWW-Authenticate`; rol incorrecto, otro dueño o sin acceso: 403; campos desconocidos: 422; 500 forzado sin traza; `ruff` S608; `pip-audit` | Contra la API |
| Contrato | `contracts/openapi.json` regenerado igual al versionado; 201 y 202 con `Location`, 404, 409 y 422 | Prueba de contrato |
| Carga (escala reducida) | Ver R20 | Locust |

**Justificación**: cubre los mínimos del Principio VIII, incluidas las pruebas de la sala, y cada
caso de falla que se puede mostrar en la demo del caso.

**Alternativas descartadas**: Testcontainers (duplica lo que ya levanta `docker compose`) y SQLite
en memoria (prohibido; no reproduce bloqueos).

### R20. Prueba de carga a escala reducida

**Decisión**: **Locust** con `docker compose`, a 1/10 de la escala de diseño, en dos perfiles.

- **Perfil A (sala)**: 20 000 usuarios virtuales ingresan en 60 s y consultan respetando
  `Retry-After`, con capacidad 100. Se mide el p95 de ingreso y de estado, la CPU de la base y que
  la posición nunca aumente.
- **Perfil B (compra)**: con capacidad 100, los admitidos apartan con un 30 % de contención sobre
  los mismos asientos y compran con `tok_approve`, `tok_decline` y `tok_flaky`. Se mide el p95 de
  apartar (SC-006), el ritmo de confirmación y el tiempo hasta el estado final (SC-008).

Al terminar, una verificación en la base comprueba las invariantes: cero asientos vendidos dos
veces, nunca más admitidos que la capacidad (con un muestreo cada 100 ms durante la prueba) y
ninguna compra `PENDING` después del vencimiento de su reserva. Los resultados se extrapolan en el
análisis de capacidad del README, que es el método de verificación de SC-006, SC-007 y SC-016 que
pedía CHK039. SC-009 no se puede medir en local, porque ahí no hay API Gateway ni WAF: se verifica
con la revisión de `template.yaml` y con una ráfaga contra una etapa desplegada
(`scripts/check_throttling.py`). En local se comprueba el 503 con `Retry-After` con la base
saturada.

**Alternativas descartadas**: k6 (usa JavaScript, no el lenguaje del proyecto), JMeter (pesado) y
una prueba a escala real (no la exige el caso y tiene costo).

### R21. Análisis de capacidad (Principio IX)

**Supuestos**:

- 200 000 aficionados. La mitad llega en el primer minuto, y se diseña para ráfagas de 3 000
  ingresos por segundo.
- 1 000 accesos simultáneos.
- Turnos de 2 a 3 minutos en promedio y 2,5 asientos por compra.

**Tasa por endpoint, costo y concurrencia de Lambda**:

| Endpoint | Pico (peticiones/s) | Trabajo en la base | Duración estimada | Lambdas concurrentes |
|---|---|---|---|---|
| `POST /turns` (ingreso) | 3 000 durante 60 a 90 s | `nextval` + 2 inserciones + 2 lecturas por índice | 25 ms | 75 |
| `GET /turns/{id}` (estado) | 4 100 | 1 lectura por PK (con la fila de la sala) | 10 ms | 41 |
| `POST /reservations` | 50 (más los rechazos 409) | Transacción con bloqueos `NOWAIT` | 30 ms | 2 |
| `GET /reservations/{id}` | 100 | 1 lectura | 10 ms | 1 |
| `POST /purchases` | 30 | 1 transacción + outbox | 25 ms | 1 |
| `GET /purchases/{id}` | 150 | 1 lectura | 10 ms | 2 |
| **API (total)** | **~7 450** | | | **~125 en promedio, ~250 con variación** |
| Consumidor de pagos | 30 mensajes/s | 2 transacciones cortas + la pasarela (~300 ms) | ~500 ms | 15 (tope de 30) |
| Ticker | 5 transacciones/s | Sobre ~1 000 turnos admitidos | — | 1 |

**Límites de la pasarela de pago**:

- Con 1 000 admitidos se esperan unas 30 compras por segundo, es decir, unos 30 cobros por segundo.
- El consumidor admite como máximo 30 invocaciones a la vez (`MaximumConcurrency`). Con ~300 ms por
  cobro, son unos 100 cobros por segundo, más del triple de lo esperado.
- La pasarela simulada no tiene límite. Un proveedor real debe admitir al menos esa tasa. Si admite
  menos, se baja `MaximumConcurrency` (la cola absorbe la diferencia) y, si el atraso de la cola se
  acerca al vencimiento de las reservas, se baja la capacidad de la sala.

**Conexiones a PostgreSQL**:

- Hasta 400 contenedores de la API (concurrencia reservada), más 30 del consumidor y 1 del ticker,
  con una conexión cada uno hacia RDS Proxy.
- Transacciones concurrentes reales ≈ 7 500 transacciones/s × ~3 ms ≈ 25. RDS Proxy se configura
  con unas 200 conexiones hacia la base, un margen de 8 veces.
- `max_connections` de una instancia de 64 GB supera las 5 000.

**CPU de la base**:

- Inserciones: 3 000/s × 0,3 ms ≈ 0,9 vCPU.
- Lecturas: 4 400/s × 0,1 ms ≈ 0,45 vCPU.
- Resto: ≈ 0,25 vCPU.
- **Total: unas 1,6 vCPU.** En una `db.r6g.2xlarge` (8 vCPU, 64 GB) es un 20 % de uso, que deja
  margen para ráfagas, autovacuum y WAL. Para producción conviene almacenamiento io2 o Aurora
  PostgreSQL, por las más de 3 000 confirmaciones por segundo durante el ingreso masivo.
- Los turnos ocupan unos 30 MB para 200 000 filas, y las claves de idempotencia, unos 100 MB por
  día. Ambos son irrelevantes.

**Throttling (API Gateway)**:

| Alcance | Tasa (peticiones/s) | Ráfaga |
|---|---|---|
| Etapa (por defecto) | 8 000 | 4 000 |
| `POST /v1/matches/{matchId}/turns` | 3 000 | 3 000 |
| `GET /v1/matches/{matchId}/turns/{turnId}` | 5 000 | 2 500 |
| `POST /v1/matches/{matchId}/reservations` | 300 | 300 |
| `POST /v1/reservations/{reservationId}/purchases` | 200 | 200 |
| Listados y consultas de reservas y compras | 500 | 250 |

**Límites de cuenta**:

- API Gateway: 10 000 peticiones/s por defecto, por encima del pico de unas 7 450.
- Lambda: 1 000 de concurrencia por defecto, contra 400 + 30 + 1 reservadas. Conviene pedir que se
  amplíe a 3 000 antes de la venta.

**Velocidad de la fila**:

- 1 000 lugares ÷ 2 a 3 minutos por turno ≈ 5,5 a 8 admisiones por segundo.
- Vender 40 000 asientos, unas 16 000 compras, toma entre 25 y 40 minutos, lo que coincide con el
  supuesto de la spec.
- Subir la capacidad acelera la venta y aumenta sobre todo el tráfico de los admitidos (apartar y
  comprar), que es la parte barata.

**Si llegan los 200 000 en 10 s** (unas 20 000 peticiones por segundo):

- API Gateway admite 3 000 ingresos por segundo y rechaza el resto con 429 y `Retry-After` con
  variación aleatoria. Todos ingresan en unos 70 s.
- En ese caso, el orden de llegada depende en parte de los reintentos. Una fila previa a la apertura
  con orden aleatorio está fuera de alcance (supuesto de la spec).

**Qué falla primero y qué hacer**:

1. Sin RDS Proxy, se agotan las conexiones.
2. Con clientes que ignoran `Retry-After`, se llega al throttling de etapa. WAF limita a cada
   usuario.
3. Con la base por encima del 60 % de CPU, se usa una réplica de lectura para el estado (R2).

---

## G. Fundamentos del stack

### R22. Acceso a datos y migraciones

**Decisión**:

- **psycopg 3**, sincrónico, con `psycopg_pool`, y SQL explícito y parametrizado en
  `repositories/`.
- Migraciones en SQL numeradas, aplicadas con **dbmate**, que en local corre como contenedor de
  `docker compose`.
- Los datos iniciales, un partido con zonas, asientos y sala, en `seed/`.

**Justificación**:

- Lambda atiende una petición a la vez por contenedor, así que el modelo asíncrono no aporta
  rendimiento.
- El SQL explícito muestra los bloqueos y las restricciones, que son el corazón del caso.
- dbmate no agrega dependencias de Python al paquete de Lambda, lo que ayuda al arranque en frío.

**Alternativas descartadas**:

- SQLAlchemy ORM: abstracción y tamaño de paquete innecesarios, y oculta los bloqueos.
- asyncpg: obliga a hacer todo asíncrono.
- Alembic: requiere SQLAlchemy.
- yoyo-migrations: otra dependencia de Python.

### R23. Autenticación

**Decisión**:

- **PyJWT** con RS256 fijado y validación de `exp`, `iss` y `aud`.
- En local, un emisor simulado: `scripts/issue_token.py` firma con un par de claves de desarrollo
  que se genera en una carpeta ignorada por git, y la API lee la clave pública de una variable de
  entorno.
- En AWS, Cognito, validado contra el JWKS del user pool. El emisor simulado queda deshabilitado por
  configuración.
- El rol sale del claim `cognito:groups`. Un usuario con los dos grupos se trata como `admin` y no
  puede comprar, porque el rol más restrictivo para comprar prevalece (CHK026).

**Alternativas descartadas**:

- python-jose: mantenimiento irregular.
- Authorizer Cognito en API Gateway: rechazaría los tokens inválidos antes de la Lambda, pero
  duplica la validación y exige adaptar sus respuestas a Problem Details. Queda como siguiente
  paso.

### R24. Pasarela de pago simulada

**Decisión**: un módulo en el mismo proceso, `integrations/payment_gateway.py`, sin interfaz
abstracta (Principio VII), con comportamiento determinista según el `payment_token` de la compra:

| Token | Comportamiento |
|---|---|
| `tok_approve` | Aprueba |
| `tok_decline` | Rechaza |
| `tok_flaky` | Falla de forma transitoria 2 veces y luego aprueba |
| `tok_timeout` | Siempre falla por timeout |
| `tok_slow` | Aprueba después de un retraso configurable |

La referencia del cobro se deriva de la clave de idempotencia, así que la misma clave produce el
mismo cobro. SC-002 se mide contando referencias de cobro distintas por compra (CHK015).

**Alternativas descartadas**: un servicio simulado en su propio contenedor, o stripe-mock. Ambos
agregan infraestructura, y en AWS habría que alojarlos.

### R25. Ejecución local

**Decisión**: `docker compose up` levanta estos servicios:

| Servicio | Qué hace |
|---|---|
| `db` | PostgreSQL 16, en el puerto 5433 del host |
| `migrate` | dbmate: aplica las migraciones y los datos iniciales, y termina |
| `sqs` | ElasticMQ en el puerto 9324: cola `payments` y su DLQ, con la redirección configurada |
| `sqs-ui` | Interfaz web de ElasticMQ en el puerto 9325 (imagen aparte desde la versión 1.7) |
| `api` | uvicorn con la aplicación FastAPI |
| `ticker` | El mismo código del handler, en un bucle |
| `payments-consumer` | Un sondeo largo sobre ElasticMQ que invoca el mismo handler con un evento con forma de SQS, borra los éxitos y deja visibles los fallos, como `ReportBatchItemFailures` |
| `tests` (perfil `test`) | Las pruebas y la puerta de calidad en Linux, con la etapa `dev` de la imagen y `./backend` montado |

**Justificación**: un solo comando, el mismo código que en Lambda, y la URL de SQS configurable por
variable de entorno (Restricciones técnicas).

**Alternativas descartadas**:

- LocalStack: más pesado; ElasticMQ basta para SQS.
- `sam local`: no emula los mapeos de origen de eventos de SQS ni las programaciones.

### R26. Herramientas de calidad

**Decisión**: `uv` (con `uv.lock` como archivo de bloqueo), `ruff` (con la regla `S608` activa),
`mypy --strict`, `pytest` con `httpx`, `pip-audit` y `cfn-lint` en el grupo `dev`; `locust` en un
grupo `load` aparte, para no instalarlo en cada entorno de pruebas; y `uvicorn` en el grupo
`server`, que solo usan los contenedores locales.

**Justificación**: es lo que piden los Principios V a VIII. `uv` da un lock reproducible y rápido.
