<!--
Sync Impact Report
==================
Cambio de versión: 1.0.0 → 1.1.0 (MINOR: se añade un principio y se amplían secciones; no se
elimina ni se debilita ninguna regla existente)
Principios añadidos:
  (nuevo) → IX. Gestión de demanda y sala de espera virtual
Principios modificados (ampliados, sin cambio de título):
  V. Seguridad por defecto: 403 cubre también "sin acceso vigente de la sala"; validación del
     acceso en el backend; la sala complementa el throttling.
  VI. Observabilidad: métricas de la sala y alarma de admisión detenida.
  VII. Capas, tipado y simplicidad: los procesos programados (expiración y admisión) son
     adaptadores delgados.
  VIII. Pruebas que demuestran los invariantes: pruebas mínimas de la sala y vencimiento del
     acceso manipulando la base.
  Principios I, II, III y IV: sin cambios de texto.
Secciones modificadas:
  Contexto de diseño: 1 000 accesos simultáneos como valor inicial.
  Restricciones técnicas: sala de espera, IaC, ejecución local y configuración.
  Flujo de trabajo de desarrollo: el README incluye el análisis de capacidad de la sala.
  Gobernanza: el rango de principios que admiten desviaciones pasa a II–IX.
Secciones eliminadas: ninguna
Plantillas dependientes: no se modifican en este comando (leen la constitución al ejecutarse).
Impacto en especificaciones en curso:
  specs/001-venta-entradas-mundial/spec.md ya incluye la sala (Historia 5, FR-030 a FR-037) y es
  coherente con el Principio IX: plazo de acceso de 2 minutos (FR-034), capacidad configurable
  (FR-031), un turno por usuario (FR-032) y comprar exige reserva activa, no acceso (FR-030).
TODOs diferidos: ninguno
-->

# Constitución de Ventas-Entradas

## Principios fundamentales

Las palabras **DEBE**, **NO DEBE**, **DEBERÍA** y **PUEDE** equivalen a MUST, MUST NOT, SHOULD y
MAY de RFC 2119. Cada regla DEBE poder comprobarse con una prueba, una revisión del código o de
la plantilla SAM, o un comando de la puerta de calidad.

Contexto de diseño: 200 000 aficionados intentan comprar 40 000 asientos de un partido del
Mundial en los primeros 10 minutos de la venta. Como valor inicial de diseño, 1 000 de ellos
acceden a la vez al proceso de compra y el resto espera en una sala de espera virtual
(Principio IX).

### I. Cero sobreventa y consistencia transaccional (NO NEGOCIABLE)

- La garantía de que un asiento se vende una sola vez DEBE residir en PostgreSQL, no en el código
  de la aplicación, en cachés ni en bloqueos en memoria: una restricción `UNIQUE` (por ejemplo,
  sobre `(match_id, seat_id)` de los asientos vendidos) DEBE impedir una segunda venta aunque falle
  cualquier otra capa.
- Todo cambio de estado de un asiento DEBE ocurrir dentro de una transacción que primero bloquea
  sus filas con `SELECT … FOR UPDATE` (se PUEDE usar `NOWAIT` o `SKIP LOCKED`). Una operación que
  bloquea varios asientos DEBE hacerlo en orden determinista (`ORDER BY` identificador de asiento)
  para evitar interbloqueos. Si algún asiento ya no está disponible, la operación DEBE fallar
  completa con 409.
- Una operación de negocio (apartar, confirmar compra, cancelar, expirar) DEBE ser exactamente una
  transacción de base de datos: se guarda completa, incluidos su registro de idempotencia y su fila
  de outbox, o no se guarda nada. Cualquier error DEBE provocar rollback.
- Una transacción abierta NO DEBE incluir llamadas de red a otros servicios (SQS, pasarela de pago,
  HTTP); los efectos externos salen después del commit mediante outbox (Principio III).
- Toda decisión que dependa del tiempo (creación, expiración, vigencia) DEBE usar `now()` de
  PostgreSQL dentro de la consulta. El código NO DEBE usar el reloj de la aplicación
  (`datetime.now()`, `time.time()`) para decisiones de negocio; ese reloj solo PUEDE usarse en logs
  y métricas. Las columnas de tiempo DEBEN ser `timestamptz`.
- El esquema DEBE declarar las reglas que la base puede hacer cumplir: `NOT NULL`, `FOREIGN KEY`,
  `UNIQUE` y `CHECK` (estados válidos, `expires_at > created_at`, montos no negativos).

**Verificación**: pruebas de concurrencia del Principio VIII; revisión de las migraciones
(restricciones presentes); ninguna aparición de `datetime.now` ni `time.time` en `services/` ni en
`repositories/`.

**Justificación**: con muchas instancias de Lambda en paralelo, la base es el único punto
compartido capaz de serializar el acceso a un asiento, y los relojes de los contenedores pueden
diferir. Vender un asiento dos veces es el único fallo que el negocio no puede compensar.

### II. Reserva temporal de asientos (300 s)

- El sistema DEBE apartar los asientos seleccionados en una reserva antes de iniciar el pago. NO
  DEBE existir compra sin una reserva `ACTIVE` previa del mismo aficionado.
- Cada reserva dura exactamente 300 segundos: `expires_at` DEBE calcularse en PostgreSQL como
  `now() + interval '300 seconds'` en la misma sentencia que crea la reserva, y NO DEBE modificarse
  después (no hay extensiones). La duración DEBE definirse en un único lugar del código.
- La reserva DEBE tener al menos los estados `ACTIVE`, `CONFIRMED`, `EXPIRED` y `CANCELLED`, con
  estas transiciones:
  - `ACTIVE → CONFIRMED`: solo si el pago se confirmó y `expires_at > now()` en la misma
    transacción que confirma. Ninguna reserva DEBE pasar a `CONFIRMED` con `expires_at <= now()`.
  - `ACTIVE → EXPIRED`: automática cuando `expires_at <= now()` sin pago confirmado.
  - `ACTIVE → CANCELLED`: por decisión de su dueño.
  - `CONFIRMED`, `EXPIRED` y `CANCELLED` son estados finales.
- Mientras `expires_at > now()`, los asientos de una reserva no confirmada DEBEN permanecer
  bloqueados y todo otro intento de apartarlos DEBE fallar con 409. Esto aplica también a una
  reserva `CANCELLED`: cancelar NO DEBE liberar los asientos antes de `expires_at`.
- Al confirmarse el pago, los asientos DEBEN pasar a vendidos (confirmados) de forma permanente. Al
  vencer `expires_at` sin confirmación, DEBEN volver a estar disponibles para otros aficionados sin
  intervención manual.
- La corrección NO DEBE depender de un proceso periódico: toda consulta de disponibilidad o de
  estado DEBE comparar `expires_at` con `now()`. La API NO DEBE devolver `ACTIVE` para una reserva
  con `expires_at <= now()`; DEBE reportarla como `EXPIRED`. El proceso que persiste el cambio a
  `EXPIRED` DEBE ser idempotente y seguro de ejecutar en paralelo.
- Toda respuesta que represente una reserva DEBE incluir `expires_at` en formato RFC 3339 en UTC,
  para que el frontend muestre la cuenta regresiva. DEBERÍA incluir también la hora actual de la
  base (`server_time`) para que el cliente compense el desfase de su reloj.

**Verificación**: pruebas contra PostgreSQL real que fijan `expires_at` en el pasado directamente
en la base y comprueban: estado `EXPIRED` en la API, asientos disponibles de nuevo y confirmación
rechazada con 409; prueba de que una reserva cancelada mantiene los asientos bloqueados hasta
`expires_at`; prueba de que `expires_at - created_at = 300 s`.

**Justificación**: el bloqueo temporal protege al aficionado mientras paga sin retener inventario
indefinidamente. Mantener bloqueados los asientos de una reserva cancelada deja un único camino de
liberación (el vencimiento) y evita ciclos de apartar y cancelar para pasar asientos a un comprador
concreto o para sondear el inventario.

### III. Idempotencia y resiliencia

- Toda operación que crea recursos (`POST`) DEBE exigir el encabezado `Idempotency-Key`. La clave
  DEBE guardarse por dueño `(user_id, key)`, junto con una huella del cuerpo de la petición y el
  código y cuerpo de la primera respuesta, en la misma transacción que la operación, y conservarse
  al menos 24 h:
  - Misma clave y mismo cuerpo: DEBE devolver la respuesta guardada sin repetir efectos.
  - Misma clave y cuerpo distinto: 422.
  - Misma clave mientras la primera ejecución sigue en curso: 409, o esperar y devolver la
    respuesta guardada.
  - Clave ausente o mal formada: 422.
- La confirmación de compra DEBE ser idempotente de punta a punta: reintentos del cliente, mensajes
  duplicados o reentregas NO DEBEN cobrar dos veces ni emitir entradas duplicadas.
- Todo consumidor de SQS DEBE ser idempotente: registra el identificador del mensaje o evento
  procesado (o se protege con una transición de estado condicional) en la misma transacción que su
  efecto, de modo que procesar un mensaje dos veces produzca el mismo resultado que una vez.
- Los consumidores DEBEN reportar fallos parciales del lote (`ReportBatchItemFailures`) para no
  reprocesar los mensajes que ya tuvieron éxito.
- Ante fallas transitorias de otro servicio (timeouts, errores de conexión, 5xx, throttling), el
  código DEBE reintentar con espera exponencial de 1 s, 2 s y 4 s, con un máximo de 3 reintentos
  (4 intentos en total). Los errores de negocio y los 4xx NO DEBEN reintentarse. Agotados los
  reintentos, una petición síncrona DEBE responder 503 con Problem Details y el procesamiento de un
  mensaje DEBE fallar para que SQS lo reentregue.
- Los eventos que deban publicarse tras un cambio en la base DEBEN escribirse en una tabla outbox
  dentro de la misma transacción; un publicador separado los envía a SQS y los marca como enviados.
  NO DEBE publicarse en SQS desde la transacción de negocio ni justo después del commit sin outbox.
- Toda cola SQS DEBE tener una DLQ, con `RedrivePolicy` y `maxReceiveCount` explícitos en la
  plantilla SAM. El `VisibilityTimeout` de cada cola DEBE ser al menos 6 veces el timeout de la
  Lambda que la consume.

**Verificación**: pruebas de idempotencia del Principio VIII; prueba unitaria de la política de
reintentos (esperas de 1, 2 y 4 s y corte en el máximo); revisión de la plantilla SAM (DLQ,
`maxReceiveCount`, `VisibilityTimeout`).

**Justificación**: en el pico, los timeouts y los reintentos del cliente son la norma; SQS entrega
al menos una vez; y publicar fuera de la transacción pierde o duplica eventos si el proceso falla
entre el commit y el envío.

### IV. Contrato de API primero

- El contrato (rutas, métodos, códigos y esquemas) DEBE definirse en el plan de cada funcionalidad
  antes de implementarla.
- Toda ruta pública DEBE estar bajo `/v1`, con recursos en sustantivo plural, anidados cuando hay
  pertenencia (por ejemplo, `/v1/matches/{matchId}/seats`). Un cambio incompatible DEBE publicarse
  en una nueva versión de ruta.
- Crear un recurso de forma síncrona DEBE responder 201 con encabezado `Location` hacia el recurso
  creado. Aceptar trabajo asíncrono DEBE responder 202 con `Location` hacia un recurso de estado
  consultable.
- Los errores DEBEN usar el código correcto: 404 para un recurso inexistente; 409 para un conflicto
  con el estado actual (asiento no disponible, reserva vencida o no activa, operación en curso);
  422 para una entrada inválida.
- Las colecciones DEBEN paginarse por cursor: parámetros `cursor` (opaco) y `limit` (con máximo
  documentado), respuesta con `next_cursor` (`null` al final) y orden estable sobre una clave
  única. NO DEBE usarse paginación por offset. Los filtros son parámetros de consulta documentados.
- `contracts/openapi.json` DEBE generarse desde la aplicación FastAPI con un comando del
  repositorio y versionarse. Una prueba DEBE regenerarlo y fallar si difiere del archivo
  versionado.
- Cada endpoint DEBE declarar en OpenAPI sus respuestas de error con el esquema Problem Details.

**Verificación**: prueba de que el contrato está al día; pruebas de API que comprueban 201 y 202
con `Location`, 404, 409 y 422; revisión de `contracts/openapi.json`.

**Justificación**: el diseño de los endpoints es parte de lo que se evalúa, y un contrato generado
desde el código y comprobado por una prueba no puede desalinearse en silencio de la implementación.

### V. Seguridad por defecto

- Todo endpoint DEBE exigir un JWT válido, salvo `GET /v1/health`. La validación DEBE comprobar
  firma, `exp`, `iss` y `aud`, con el algoritmo fijado explícitamente (nunca `none`). En local se
  usa un emisor simulado; en AWS, Cognito o el emisor configurado. El emisor simulado NO DEBE estar
  habilitado en el despliegue en AWS.
- Los roles son `fan` y `admin`, tomados del token. Cada endpoint DEBE declarar los roles que
  admite. El acceso a reservas y compras DEBE verificar que el `sub` del token sea su dueño, salvo
  para `admin` cuando la especificación lo permita explícitamente.
- 401 DEBE significar "sin token, o token inválido o vencido" e incluir
  `WWW-Authenticate: Bearer`; 403 DEBE significar "autenticado pero sin el rol requerido, sin ser
  el dueño o sin acceso vigente de la sala de espera (Principio IX)". NO DEBEN usarse
  indistintamente.
- El acceso al proceso de compra DEBE validarse en el backend contra el estado persistido de la
  sala de espera (Principio IX); el frontend, los datos enviados por el cliente o un token de
  acceso no verificado contra la base NO DEBEN bastar. Un acceso es personal: está ligado al `sub`
  del token y no se transfiere.
- Todo error DEBE responderse con Problem Details (RFC 9457, `application/problem+json`, campos
  `type`, `title`, `status`, `detail` e `instance`). Las respuestas NO DEBEN contener trazas, SQL,
  rutas internas ni mensajes de excepción; un 500 DEBE devolver un mensaje genérico con el
  `correlation_id`.
- Toda entrada (cuerpo, ruta, consulta y encabezados) DEBE validarse con modelos Pydantic v2; los
  modelos de petición DEBEN rechazar campos desconocidos (`extra="forbid"`).
- Todo SQL DEBE estar parametrizado. NO DEBE construirse SQL concatenando o interpolando valores;
  la regla `S608` de ruff DEBE estar activa.
- Los secretos NO DEBEN estar en el repositorio: variables de entorno en local (`.env` ignorado por
  git y `.env.example` sin valores reales) y Secrets Manager en AWS.
- CORS DEBE limitarse a una lista explícita de orígenes por entorno; NO DEBE usarse `*`.
- API Gateway DEBE tener throttling (rate y burst) explícito en la plantilla SAM; el exceso
  responde 429. La sala de espera complementa este throttling y NO DEBE reemplazarlo.
- Las dependencias DEBEN fijarse con un archivo de bloqueo, y `pip-audit` DEBE terminar sin
  vulnerabilidades conocidas; toda excepción DEBE justificarse en el README.

**Verificación**: pruebas de 401 frente a 403 (sin token, token vencido, rol incorrecto, otro
dueño, sin acceso vigente de la sala); prueba del formato Problem Details, incluido un 500 forzado
sin traza; `ruff` con `S608`; `pip-audit`; revisión de la plantilla SAM (throttling y CORS).

**Justificación**: son los mínimos de seguridad de los lineamientos enterprise del caso, y
activarlos desde el inicio cuesta menos que añadirlos sobre un sistema ya construido. Validar el
acceso de la sala solo en el cliente permitiría saltarse la fila con un cliente modificado.

### VI. Observabilidad

- Los logs DEBEN ser JSON estructurados emitidos con AWS Lambda Powertools (Logger), con
  `correlation_id` en cada línea.
- El `correlation_id` DEBE tomarse del encabezado `X-Correlation-ID` o generarse si falta,
  devolverse en la respuesta, propagarse en los atributos de los mensajes SQS y registrarse en los
  consumidores, de modo que una compra pueda seguirse de punta a punta.
- Los logs NO DEBEN contener datos personales ni secretos: nombres, correos, documentos, datos de
  pago, tokens JWT ni el encabezado `Authorization`. Para identificar al usuario solo PUEDE usarse
  su identificador opaco.
- El sistema DEBE emitir métricas con Powertools Metrics de latencia, errores, profundidad y
  antigüedad de la cola y de la DLQ, y de eventos de negocio: reservas creadas, vencidas,
  canceladas y confirmadas, y conflictos de asiento (409). DEBE emitir también métricas de la sala
  de espera: usuarios en espera, accesos vigentes frente a la capacidad, accesos concedidos,
  accesos vencidos sin uso y tiempo de espera hasta el acceso.
- Las trazas DEBEN usar X-Ray mediante Powertools Tracer, con `Tracing: Active` en las Lambdas y en
  API Gateway. En local el tracer PUEDE desactivarse por variable de entorno; el formato de los
  logs NO DEBE cambiar.
- `GET /v1/health` DEBE existir sin autenticación, comprobar la conexión a PostgreSQL y responder
  200 o 503 sin revelar detalles internos.
- La plantilla SAM DEBERÍA definir una alarma cuando la DLQ tenga mensajes y otra cuando haya
  usuarios en espera y lugares libres pero no se concedan accesos durante más de un minuto.

**Verificación**: prueba de que el `correlation_id` de la petición aparece en la respuesta y en el
mensaje encolado; prueba del endpoint de salud con la base caída (503); revisión de que los logs
no contienen datos personales; revisión de que las métricas de la sala se emiten.

**Justificación**: en un pico de 10 minutos no hay tiempo de reproducir fallas; diagnosticar
depende de poder seguir una compra concreta y de ver crecer la cola antes de que el sistema
colapse. Una sala que deja de admitir parece, para el usuario, una caída total del servicio.

### VII. Capas, tipado y simplicidad

- El código DEBE organizarse en `routers → services → repositories`, con dependencias solo hacia
  abajo:
  - routers: HTTP (validación, códigos, encabezados, dependencias de FastAPI); NO DEBEN acceder a
    la base.
  - services: reglas de negocio y límites de transacción; NO DEBEN importar FastAPI.
  - repositories: SQL; NO DEBEN contener reglas de negocio ni conocer HTTP.
- Los handlers de Lambda (Mangum para HTTP, los consumidores de SQS y los procesos programados de
  expiración y de admisión de la sala) DEBEN ser adaptadores delgados que delegan en los mismos
  services.
- `mypy --strict` DEBE pasar sin errores. Cada `# type: ignore` DEBE indicar el código de error y
  justificarse en un comentario.
- `ruff check` y `ruff format --check` DEBEN pasar sin errores, con la configuración en
  `pyproject.toml`.
- NO DEBEN crearse abstracciones especulativas: interfaces o clases base con una sola
  implementación, repositorios genéricos, fábricas, ni capas o configuraciones para casos
  hipotéticos. Toda complejidad adicional DEBE justificarse en la tabla Complexity Tracking del
  plan.

**Verificación**: `mypy --strict`, `ruff check` y `ruff format --check`; revisión de imports por
capa (ningún `fastapi` en `services/` y ningún SQL fuera de `repositories/`).

**Justificación**: el autor debe poder explicar y cambiar en vivo cualquier parte del código; capas
claras y sin indirecciones innecesarias lo hacen posible, y el tipado estricto detecta errores
antes de llegar a las pruebas.

### VIII. Pruebas que demuestran los invariantes

- La concurrencia y la idempotencia DEBEN probarse contra PostgreSQL real (15+, la misma versión
  mayor que en producción) levantado con docker compose. NO DEBEN usarse mocks ni bases en memoria
  (por ejemplo, SQLite) en lugar de la base en estas pruebas.
- Las pruebas de concurrencia DEBEN lanzar peticiones simultáneas con conexiones separadas y
  comprobar el resultado en la base; como mínimo:
  - N aficionados apartan el mismo asiento a la vez: exactamente 1 éxito, N−1 respuestas 409 y un
    solo dueño en la base.
  - Dos confirmaciones simultáneas de la misma reserva: un solo cobro y un solo juego de entradas.
- Las pruebas de idempotencia DEBEN comprobar, como mínimo:
  - La misma `Idempotency-Key` enviada en serie y en paralelo crea un solo recurso y devuelve la
    misma respuesta.
  - La misma clave con otro cuerpo responde 422.
  - Un mensaje SQS procesado dos veces produce un solo efecto.
- Las pruebas de la sala de espera DEBEN comprobar, como mínimo:
  - Con capacidad N, M > N usuarios ingresan a la vez: exactamente N accesos vigentes en la base y
    M−N usuarios en espera.
  - Accesos concedidos y terminados de forma concurrente nunca superan N.
  - Un mismo usuario que ingresa varias veces en paralelo obtiene un solo turno.
  - Apartar sin acceso, o con un acceso vencido, responde 403 y no crea ninguna reserva.
  - Ingresar a la sala no cambia el estado de ningún asiento, y el vencimiento del acceso no cambia
    el `expires_at` ni el estado de una reserva existente.
  - Cambiar la capacidad o la vigencia en la configuración cambia el comportamiento sin cambiar
    código.
- Las pruebas de expiración, de reservas y de accesos de la sala, DEBEN manipular `expires_at` y
  `access_expires_at` en la base en lugar de simular el reloj de la aplicación.
- Los mocks solo PUEDEN usarse para servicios externos de terceros (por ejemplo, la pasarela de
  pago simulada) y en pruebas unitarias que no tocan la base.

**Verificación**: la suite corre con un comando contra el PostgreSQL del docker compose y forma
parte de la puerta de calidad de cada fase.

**Justificación**: un mock de la base no reproduce bloqueos, restricciones ni aislamiento
transaccional, que son justamente lo que garantiza la ausencia de sobreventa y que la sala nunca
admita a más usuarios que su capacidad.

### IX. Gestión de demanda y sala de espera virtual

- El sistema DEBE implementar una sala de espera virtual por partido que controle el acceso al
  proceso de compra (selección y apartado de asientos). Un usuario solo PUEDE apartar asientos con
  un acceso vigente concedido por la sala; los usuarios que exceden la capacidad DEBEN esperar en
  la sala, sin llegar a la selección ni al apartado de asientos.
- La capacidad (accesos vigentes simultáneos por partido) DEBE ser configurable. El valor inicial
  de diseño es 1 000 usuarios: es un supuesto que DEBE justificarse en el análisis de capacidad del
  plan (conexiones a PostgreSQL, concurrencia de Lambda y límites de la pasarela de pago) y
  ajustarse según pruebas de carga y la capacidad real de la infraestructura.
- La cantidad de accesos vigentes de un partido NUNCA DEBE superar la capacidad, aunque se
  concedan y terminen accesos de forma concurrente. Este límite DEBE garantizarse en un
  almacenamiento compartido con operaciones atómicas (PostgreSQL, salvo que el plan justifique otro
  en Complexity Tracking), no en la memoria de una instancia ni en el frontend. El orden de
  admisión DEBE ser determinista y basarse en datos persistidos (por defecto, orden de llegada),
  no en qué instancia atiende cada petición.
- Un usuario NO DEBE tener más de un turno vigente (en espera o con acceso) por partido; volver a
  ingresar DEBE devolver el turno existente. Esta regla DEBE estar respaldada por una restricción
  `UNIQUE` en la base sobre los turnos vigentes, además de la `Idempotency-Key` del Principio III.
- El acceso concedido DEBE vencer: `access_expires_at` se calcula con `now()` de PostgreSQL en la
  misma sentencia que concede el acceso, a partir de una duración configurable. El lugar que ocupa
  en la capacidad DEBE liberarse a más tardar cuando el acceso vence sin haberse usado para apartar,
  o cuando la reserva creada con él llega a un estado final: ningún lugar queda ocupado más que la
  vigencia del acceso más los 300 s de la reserva.
- La corrección NO DEBE depender de un proceso periódico: un acceso con
  `access_expires_at <= now()` NO DEBE permitir apartar, aunque el proceso que libera lugares y
  admite al siguiente usuario se haya atrasado. Ese proceso DEBE ser idempotente y seguro de
  ejecutar en paralelo; su atraso solo PUEDE demorar admisiones, nunca hacer superar la capacidad.
- La validación del acceso DEBE hacerse en el backend, en `services/`, contra el turno persistido
  y dentro de la misma transacción que crea la reserva. Sin acceso vigente, la operación DEBE
  responder 403 (Principio V) indicando el estado del turno, sin crear la reserva.
- Las operaciones de la sala (ingresar y consultar estado o posición) NO DEBEN bloquear filas de
  asientos ni de reservas, ni competir con las transacciones de inventario. Sus respuestas DEBEN
  indicar el estado del turno (en espera, con acceso o terminado, con el motivo), la posición
  mientras espera, `access_expires_at` y `server_time` en RFC 3339 UTC si tiene acceso, y cuándo
  volver a consultar (`Retry-After` o un campo equivalente) para que los clientes no saturen la API.
- La capacidad, la vigencia del acceso y el intervalo de consulta DEBEN leerse de configuración
  (por partido o por variable de entorno) definida en un único lugar; cambiarlos NO DEBE requerir
  cambios en la lógica de negocio.
- La sala NO DEBE alterar la reserva temporal del Principio II: no crea, extiende, acorta ni libera
  reservas, y comprar exige una reserva `ACTIVE`, no un acceso vigente. El fin de un turno PUEDE
  depender de la reserva (confirmación o vencimiento), pero la reserva NO DEBE depender de la sala.
- Ingresar a la sala o recibir acceso NO DEBE crear, bloquear ni prometer asientos: la
  disponibilidad solo se decide al apartar (Principios I y II). Las respuestas de la sala NO DEBEN
  afirmar ni insinuar que el usuario tiene entradas aseguradas.
- La sala complementa, y NO DEBE reemplazar, el throttling de API Gateway (Principio V) ni la
  garantía de cero sobreventa en la base (Principio I).

**Verificación**: pruebas de la sala del Principio VIII contra PostgreSQL real; revisión del
análisis de capacidad del plan y del README; revisión de que la capacidad, la vigencia y el
intervalo de consulta no están fijos en el código; revisión de que la verificación del acceso
ocurre en `services/` dentro de la transacción que crea la reserva.

**Justificación**: con 200 000 usuarios para 40 000 asientos, dejar que todos lleguen al apartado
agota las conexiones de la base y multiplica la contención por los mismos asientos. La sala
convierte la sobrecarga en una fila ordenada y acota la carga que reciben la API, la base y la
pasarela de pago. Validarla en el backend y mantenerla separada de la reserva evita que un cliente
modificado se salte la fila y que una falla de la sala comprometa el inventario.

## Restricciones técnicas

- **Lenguaje y API**: Python 3.12, FastAPI y Pydantic v2.
- **Base de datos**: PostgreSQL 15+, con migraciones versionadas en el repositorio y montos en
  `NUMERIC`. Cada índice DEBE justificarse por un patrón de acceso documentado.
- **Mensajería**: Amazon SQS con DLQ para el trabajo asíncrono.
- **Cómputo**: AWS Lambda detrás de API Gateway; la aplicación FastAPI se adapta con Mangum. La
  misma aplicación DEBE ejecutarse sin cambios de código en local y en Lambda.
- **Conexiones en Lambda**: pool por contenedor creado fuera del handler (o RDS Proxy), con
  timeouts explícitos de conexión y de sentencia; el paquete DEBE mantenerse pequeño para limitar
  el arranque en frío.
- **Sala de espera virtual**: turnos y capacidad persistidos en PostgreSQL, salvo que el plan
  justifique otro almacenamiento en Complexity Tracking. El proceso que libera lugares y concede
  accesos se ejecuta en Lambda (programada o disparada por eventos) con los mismos services. Un
  servicio de sala de espera de terceros solo PUEDE usarse si se justifica en Complexity Tracking y
  cumple el Principio IX.
- **Infraestructura como código**: AWS SAM (`template.yaml`) DEBE describir las Lambdas (incluido
  el proceso de admisión de la sala), API Gateway, las colas y sus DLQ, el throttling, las trazas y
  la configuración de capacidad, vigencia del acceso e intervalo de consulta de la sala.
- **Ejecución local**: un solo comando (`docker compose up`) DEBE levantar, listos para usarse,
  PostgreSQL con las migraciones aplicadas, ElasticMQ como SQS local, la API y los procesos en
  segundo plano (consumidores, expiración y admisión de la sala). El endpoint de SQS DEBE
  configurarse por variable de entorno para apuntar a ElasticMQ o a AWS.
- **Frontend**: opcional; el backend DEBE poder usarse por completo a través de la API.

## Flujo de trabajo de desarrollo

- **Spec Kit**: cada funcionalidad DEBE seguir `/speckit-specify → /speckit-clarify →
  /speckit-plan → /speckit-tasks → /speckit-analyze → /speckit-implement`, con sus artefactos en
  `specs/`. El plan DEBE pasar el Constitution Check antes de la investigación y otra vez después
  del diseño.
- **Commits por fase**: DEBE hacerse al menos un commit al cerrar cada fase de Spec Kit
  (constitución, especificación, plan, tareas) y cada fase de `tasks.md` (Setup, Foundational,
  cada historia de usuario, Polish). Un commit NO DEBE mezclar fases. Los mensajes siguen
  Conventional Commits e indican la fase y las tareas (por ejemplo,
  `feat(us1): apartar asientos [T010-T018]`). El historial NO DEBE aplastarse en un solo commit:
  muestra cómo evolucionó el trabajo.
- **Puerta de calidad**: antes del commit que cierra una fase de implementación DEBEN pasar
  `ruff check`, `ruff format --check`, `mypy --strict`, `pytest` contra PostgreSQL real,
  `pip-audit` y la prueba del contrato OpenAPI.
- **Evidencia de uso de IA en `/ai`**: DEBE actualizarse al cerrar cada fase y cubrir:
  1. Enfoque y por qué: Spec Kit y en qué fase se usó cada herramienta.
  2. Herramientas y modelos usados, y para qué tarea.
  3. Artefactos: especificaciones, prompts clave, reglas y archivos de contexto (`CLAUDE.md`,
     `AGENTS.md`).
  4. Control de calidad: al menos 3 ejemplos concretos de propuestas de la IA corregidas o
     rechazadas, y cómo se verificaron la seguridad y las pruebas.
  5. Tokens y costo aproximados, cómo se gestionó el contexto y qué se haría distinto para gastar
     menos.
  6. Qué no se delegó y por qué, con una estimación de cuánto generó la IA.
- **Entregables del repositorio**: README (cómo levantarlo con un comando, supuestos, decisiones
  de diseño con las alternativas descartadas, el análisis de capacidad que justifica los límites
  de la sala de espera, qué quedó fuera y justificación de cualquier lineamiento no cubierto),
  diagrama de arquitectura, modelo de datos, `contracts/openapi.json` y una colección para probar
  la API (`.http`, Postman o Bruno).

## Gobernanza

- Esta constitución prevalece sobre cualquier otra práctica, guía o archivo de contexto para
  agentes (por ejemplo, `CLAUDE.md`). Ante un conflicto, se corrige el otro documento o se enmienda
  primero la constitución.
- Todo `plan.md` DEBE pasar el Constitution Check principio por principio. Una desviación de los
  Principios II a IX DEBE registrarse en Complexity Tracking, con su justificación y la
  alternativa más simple descartada, y reflejarse en el README. El Principio I no admite
  excepciones.
- `/speckit-analyze` DEBE tratar todo conflicto con la constitución como CRÍTICO, y
  `/speckit-implement` NO DEBE ejecutarse mientras exista uno.
- **Enmiendas**: se hacen con `/speckit-constitution`, incluyen el Sync Impact Report, revisan el
  impacto en las especificaciones y planes en curso y se guardan en un commit propio
  (`docs: amend constitution to vX.Y.Z`).
- **Versionado semántico**: MAJOR para eliminar o redefinir principios de forma incompatible;
  MINOR para añadir un principio o sección, o ampliar materialmente una regla; PATCH para
  aclaraciones y redacción.
- **Revisión de cumplimiento**: al cerrar cada fase se ejecuta la puerta de calidad y se comprueba
  que los cambios no violan ningún principio; los hallazgos y su corrección se registran en `/ai`.

**Versión**: 1.1.0 | **Ratificada**: 2026-12-10 | **Última enmienda**: 2026-12-11
