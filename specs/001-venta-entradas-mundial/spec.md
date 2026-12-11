# Especificación de funcionalidad: Venta de entradas para un partido del Mundial

**Rama de la funcionalidad**: `001-venta-entradas-mundial`

**Creada**: 2026-12-10

**Actualizada**: 2026-12-11

**Estado**: Borrador

**Entrada**: descripción del usuario:

> Venta de entradas para un partido del Mundial. 200 000 personas intentan comprar 40 000 asientos
> en los primeros 10 minutos de la venta. Funcionalidades obligatorias:
> 1. El aficionado aparta asientos por un tiempo limitado 5 minutos.
> 2. Compra los asientos apartados sin que el sistema colapse en el pico de demanda.
> 3. Consulta el estado de su compra en cualquier momento.
> 4. Las reservas que no se pagan se liberan solas al vencer luego de 5 minutos.
>
> Criterios del negocio: nunca vender un asiento dos veces aunque haya miles de solicitudes
> simultáneas; confirmar dos veces (doble clic o reintento) no crea dos compras ni cobra dos veces;
> el vencimiento funciona aunque un proceso se atrase; el exceso de tráfico se rechaza de forma
> controlada en vez de tumbar el sistema.
> Usuarios: aficionado (compra) y administrador (consulta todo, no compra).

**Ampliación del usuario (2026-12-11)**:

> 1. Asientos específicos (zona, fila y número); el usuario puede reservar hasta 4 asientos.
> 2. El asiento dura 5 minutos en reserva, con un máximo de 4 asientos.
> 3. Con un pago rechazado, los asientos no estarán disponibles hasta que se cumplan los 5 minutos
>    desde que se inició la reserva.
> 4. Existirá una sala de espera virtual: de los 200 000 usuarios solo entrarán a comprar 1 000,
>    mientras que los 199 000 restantes estarán en la sala de espera virtual.

## Escenarios de usuario y pruebas *(obligatorio)*

### Historia de usuario 1 - Apartar asientos por 5 minutos (Prioridad: P1)

Un aficionado elige de 1 a 4 asientos específicos de un partido, cada uno por zona, fila y número, y
los aparta. Durante 5 minutos esos asientos quedan reservados para él: nadie más puede apartarlos ni
comprarlos, y el aficionado ve cuánto tiempo le queda para completar la compra.

**Por qué esta prioridad**: sin apartado no hay compra posible, y es aquí donde se garantiza que un
asiento no se venda dos veces aunque miles de aficionados lo pidan al mismo tiempo.

**Prueba independiente**: un aficionado aparta asientos de un partido y recibe la hora de
vencimiento; un segundo aficionado intenta apartar los mismos asientos y es rechazado. Entrega
valor por sí sola: protege los asientos del aficionado mientras completa la compra.

**Escenarios de aceptación**:

1. **Dado** un partido con asientos disponibles, **cuando** un aficionado aparta 2 de ellos,
   **entonces** obtiene una reserva activa con esos asientos y una hora de vencimiento exactamente
   5 minutos posterior a su creación.
2. **Dado** un asiento apartado por otro aficionado y aún no vencido, **cuando** un aficionado
   intenta apartarlo, **entonces** la solicitud se rechaza indicando que el asiento no está
   disponible.
3. **Dado** que se piden 3 asientos y uno de ellos ya no está disponible, **cuando** el aficionado
   intenta apartarlos, **entonces** no se aparta ninguno y se le indica cuál no estaba disponible.
4. **Dado** que 1 000 aficionados intentan apartar el mismo asiento en el mismo instante,
   **cuando** el sistema procesa las solicitudes, **entonces** exactamente uno lo obtiene y los
   demás reciben "no disponible".
5. **Dado** que la aplicación del aficionado repite la misma solicitud de apartado (por ejemplo,
   tras perder la conexión), **cuando** el sistema recibe la repetición, **entonces** devuelve la
   misma reserva y no crea otra.
6. **Dado** un administrador, **cuando** intenta apartar asientos, **entonces** se rechaza por
   falta de permiso.
7. **Dado** un aficionado que pide 5 asientos en una sola solicitud, **cuando** intenta
   apartarlos, **entonces** se rechaza indicando que el máximo es de 4 asientos por reserva.
8. **Dado** un aficionado con una reserva activa en un partido, **cuando** intenta apartar otros
   asientos del mismo partido, **entonces** se rechaza indicando que ya tiene una reserva activa.
9. **Dado** un aficionado que ya compró 3 entradas de un partido, **cuando** intenta apartar 2
   asientos más de ese partido, **entonces** se rechaza indicando que el máximo es de 4 asientos
   por aficionado y partido.

---

### Historia de usuario 2 - Comprar los asientos apartados en pleno pico (Prioridad: P2)

El aficionado confirma la compra de su reserva. El sistema acepta la solicitud al instante, la
procesa en orden aunque haya un pico de demanda y cobra una sola vez, aunque el aficionado haga
doble clic o su aplicación reintente. Si el pago se rechaza, la reserva sigue vigente hasta cumplir
sus 5 minutos y el aficionado puede intentar pagar de nuevo.

**Por qué esta prioridad**: convierte el apartado en venta; es el ingreso del negocio y el punto
donde un cobro duplicado o un colapso dañan la confianza del aficionado.

**Prueba independiente**: con una reserva activa, el aficionado confirma la compra dos veces
seguidas; existe una sola compra y un solo cobro y, al aprobarse el pago, los asientos quedan
vendidos a su nombre.

**Escenarios de aceptación**:

1. **Dado** una reserva activa del aficionado, **cuando** confirma la compra, **entonces** recibe de
   inmediato un identificador de compra en estado "en proceso", sin esperar a que se resuelva el
   cobro.
2. **Dado** una compra en proceso cuyo cobro se aprueba antes del vencimiento de la reserva,
   **cuando** se procesa, **entonces** la compra y la reserva quedan "confirmadas" y los asientos
   quedan vendidos al aficionado de forma permanente.
3. **Dado** una reserva activa, **cuando** el aficionado confirma dos veces (doble clic, reintento
   o desde dos pestañas), **entonces** existe una sola compra y se cobra una sola vez.
4. **Dado** una reserva vencida, **cuando** el aficionado intenta comprarla, **entonces** la
   solicitud se rechaza de inmediato indicando que la reserva venció.
5. **Dado** una compra cuyo cobro se aprueba después de que venció la reserva, **cuando** se
   procesa, **entonces** la compra termina "vencida", los asientos no se venden y el cobro se
   revierte por completo.
6. **Dado** la reserva de otro aficionado, **cuando** un aficionado intenta comprarla,
   **entonces** se rechaza por falta de permiso.
7. **Dado** un cobro rechazado por el proveedor de pagos, **cuando** se procesa, **entonces** la
   compra queda "rechazada", la reserva sigue activa y sus asientos siguen bloqueados para los
   demás aficionados hasta que se cumplan los 5 minutos desde la creación de la reserva.
8. **Dado** una compra rechazada y una reserva todavía vigente, **cuando** el aficionado intenta
   pagar de nuevo y el cobro se aprueba antes del vencimiento, **entonces** la nueva compra y la
   reserva quedan "confirmadas" y los asientos quedan vendidos al aficionado.
9. **Dado** una compra rechazada, **cuando** se cumplen los 5 minutos de la reserva sin una compra
   confirmada, **entonces** la reserva queda "vencida" y sus asientos quedan disponibles.

---

### Historia de usuario 3 - Consultar el estado de la compra en cualquier momento (Prioridad: P3)

El aficionado consulta cuando quiera en qué estado están su compra y su reserva (en proceso,
confirmada, rechazada o vencida), con los asientos, el monto y el tiempo restante. El administrador
consulta las compras y reservas de cualquier aficionado.

**Por qué esta prioridad**: como la compra se resuelve después de aceptarse, el aficionado necesita
conocer el resultado sin depender de una notificación; el administrador necesita visibilidad
durante la venta.

**Prueba independiente**: tras confirmar una compra, el aficionado consulta su estado y ve "en
proceso" y después el resultado final; otro aficionado no puede verla y un administrador sí.

**Escenarios de aceptación**:

1. **Dado** una compra en proceso, **cuando** el aficionado la consulta, **entonces** ve el estado
   "en proceso", los asientos, el monto y la hora de vencimiento de la reserva.
2. **Dado** una compra con resultado final, **cuando** el aficionado la consulta, **entonces** ve si
   quedó confirmada, rechazada o vencida y el motivo.
3. **Dado** una reserva cuyo tiempo ya pasó aunque el proceso de liberación todavía no la haya
   marcado, **cuando** el aficionado la consulta, **entonces** la ve como "vencida", nunca como
   "activa".
4. **Dado** la compra de otro aficionado, **cuando** un aficionado intenta consultarla,
   **entonces** se rechaza por falta de permiso sin revelar sus datos.
5. **Dado** un administrador, **cuando** consulta cualquier compra o reserva, o lista las de un
   partido filtrando por estado o por aficionado, **entonces** las obtiene.
6. **Dado** un aficionado con varias compras, **cuando** lista sus compras, **entonces** ve solo
   las suyas, en páginas.

---

### Historia de usuario 4 - Liberación automática de reservas vencidas (Prioridad: P4)

Si el aficionado no completa el pago en 5 minutos, la reserva vence sola y sus asientos vuelven a
estar disponibles para otros aficionados, sin intervención manual y aunque el proceso que hace la
limpieza se atrase o se detenga.

**Por qué esta prioridad**: sin ella, cada reserva abandonada saca asientos de la venta. Va después
de la compra y la consulta porque su efecto aparece a los 5 minutos de iniciada la venta, mientras
que apartar, comprar y consultar forman el recorrido principal del aficionado; aun así es
obligatoria.

**Prueba independiente**: un aficionado aparta asientos y no paga; al cumplirse los 5 minutos (en
pruebas, forzando el vencimiento), otro aficionado puede apartarlos y la reserva aparece como
vencida, incluso con el proceso de liberación detenido.

**Escenarios de aceptación**:

1. **Dado** una reserva activa sin compra confirmada, **cuando** se cumplen 5 minutos desde su
   creación, **entonces** la reserva queda "vencida" y sus asientos quedan disponibles.
2. **Dado** que el proceso de liberación está detenido o atrasado, **cuando** vence una reserva,
   **entonces** otro aficionado puede apartar sus asientos de inmediato.
3. **Dado** una reserva vencida, **cuando** el proceso de liberación la procesa dos veces o dos
   procesos la procesan a la vez, **entonces** el resultado es el mismo que con una sola vez.
4. **Dado** una reserva cuya compra se confirmó antes del vencimiento, **cuando** se cumplen los 5
   minutos, **entonces** no vence y los asientos siguen vendidos.

---

### Historia de usuario 5 - Sala de espera virtual (Prioridad: P5)

Al llegar a la venta, el aficionado entra a la sala de espera virtual del partido. Solo 1 000
aficionados a la vez pueden apartar y comprar; los demás esperan en la sala por orden de llegada,
consultan su posición y entran cuando se libera un lugar. Con 200 000 aficionados, 1 000 compran y
199 000 esperan.

**Por qué esta prioridad**: reparte el acceso de forma justa y protege al sistema en el pico sin
cambiar las reglas de apartar, comprar, consultar ni liberar. Esas cuatro funcionalidades
obligatorias se pueden construir y probar antes que la sala, con el rechazo controlado del exceso
(FR-026) como protección mientras la sala no exista.

**Prueba independiente**: con una capacidad de 2 en un partido, tres aficionados entran a la sala:
los dos primeros quedan admitidos y el tercero espera en la posición 1 sin poder apartar; cuando
termina el turno de uno de los admitidos, el tercero queda admitido y puede apartar.

**Escenarios de aceptación**:

1. **Dado** la sala de un partido con lugares libres, **cuando** un aficionado entra, **entonces**
   queda admitido y puede apartar asientos.
2. **Dado** una sala con sus 1 000 lugares ocupados, **cuando** un aficionado entra, **entonces**
   queda en espera y ve su posición en la fila.
3. **Dado** un aficionado en espera que es el primero de la fila, **cuando** se libera un lugar,
   **entonces** queda admitido sin intervención manual.
4. **Dado** un aficionado en espera, **cuando** intenta apartar asientos, **entonces** se rechaza
   indicando que debe esperar su turno y cuál es su posición.
5. **Dado** un aficionado que ya está en la sala, **cuando** vuelve a entrar (otra pestaña o
   reintento), **entonces** conserva su lugar y no se crea otro.
6. **Dado** un aficionado admitido que no aparta asientos dentro del plazo de FR-034, **cuando**
   vence ese plazo, **entonces** pierde el turno, su lugar pasa al siguiente de la fila y puede
   volver a entrar a la sala, al final de la fila.
7. **Dado** un aficionado admitido con una reserva, **cuando** su compra se confirma o su reserva
   vence, **entonces** su turno termina y su lugar pasa al siguiente de la fila.
8. **Dado** que muchos turnos terminan al mismo tiempo, **cuando** se admiten aficionados de la
   fila, **entonces** nunca hay más admitidos que la capacidad de la sala.
9. **Dado** un administrador, **cuando** consulta la sala de un partido, **entonces** ve cuántos
   aficionados esperan y cuántos están admitidos.

---

### Casos borde

- Dos aficionados apartan el mismo asiento en el mismo instante: solo uno lo obtiene; el otro
  recibe "no disponible".
- Una reserva pide varios asientos y uno ya está tomado: no se aparta ninguno (todo o nada).
- El aficionado pide más de 4 asientos, ya tiene una reserva activa en el partido, o sus entradas
  compradas más los asientos pedidos superan 4: se rechaza indicando el límite que aplica.
- El aficionado confirma a los 4 min 59 s y el cobro se aprueba después del vencimiento: la compra
  termina "vencida", los asientos no se venden y el cobro se revierte.
- Doble clic, dos pestañas o reintento tras perder la conexión al confirmar: una sola compra y un
  solo cobro.
- La aplicación repite un identificador de solicitud ya usado, pero con datos distintos: se
  rechaza como solicitud inválida, sin efectos.
- El proceso de liberación se atrasa o se detiene: los asientos vencidos igual quedan disponibles
  y la reserva se muestra "vencida".
- El proveedor de pagos rechaza el cobro: los asientos siguen bloqueados para los demás hasta que
  se cumplan los 5 minutos de la reserva; el aficionado puede reintentar el pago mientras la
  reserva siga vigente y, si no lo logra, la reserva vence y los asientos se liberan.
- El proveedor de pagos no responde o falla de forma temporal: el sistema reintenta un número
  limitado de veces sin cobrar dos veces; si la reserva vence antes de confirmar, la compra termina
  "vencida" y cualquier cobro se revierte.
- El proveedor de pagos aprueba un cobro tarde, cuando la compra ya terminó "vencida": el cobro se
  revierte.
- El reloj del dispositivo del aficionado está desajustado: la cuenta regresiva se basa en la hora
  del sistema, no en la del dispositivo.
- El aficionado intenta comprar una reserva ya confirmada o vencida: se rechaza indicando el
  motivo.
- El administrador intenta apartar o comprar: se rechaza por falta de permiso.
- Partido o asiento inexistente, o asiento que no pertenece al partido indicado: se rechaza
  indicando que no existe.
- Todos los asientos pedidos están vendidos o apartados: se informa que no están disponibles.
- Un aficionado intenta apartar sin haber sido admitido desde la sala: se rechaza indicando que
  debe esperar su turno y su posición.
- Un aficionado entra dos veces a la sala del mismo partido (dos pestañas o reintento): conserva un
  solo lugar, sin perder posición.
- Un aficionado admitido no aparta dentro del plazo: pierde el turno y puede volver a entrar al
  final de la fila; sus intentos de apartado rechazados dentro del plazo no le quitan el turno.
- Un aficionado con una reserva activa intenta apartar otros asientos: dentro del plazo de FR-034
  se rechaza indicando que ya tiene una reserva activa; con el plazo ya vencido se rechaza
  indicando que el plazo para apartar terminó y cuál es su reserva activa.
- Un aficionado que ya tiene 4 entradas del partido intenta entrar a la sala: se rechaza indicando
  que alcanzó el máximo, para no ocupar un lugar que no puede usar.
- Muchos turnos terminan a la vez: se admiten tantos aficionados como lugares quedaron libres,
  nunca más que la capacidad de la sala.
- El turno de un aficionado termina mientras su compra está en proceso o ya terminó: puede seguir
  consultando su compra y su reserva, porque consultar no requiere turno.
- La demanda supera la capacidad del sistema incluso con la sala de espera (por ejemplo, en el
  ingreso a la sala o en las consultas de posición): las solicitudes excedentes se rechazan de
  inmediato indicando cuándo reintentar; las aceptadas siguen procesándose con normalidad.
- Una solicitud de compra falla repetidamente al procesarse: se aparta para revisión del equipo de
  operaciones sin bloquear a las demás, y la compra termina en un estado final visible.

## Requisitos *(obligatorio)*

### Requisitos funcionales

**Apartado de asientos**

- **FR-001**: Un aficionado autenticado DEBE poder apartar de 1 a 4 asientos específicos de un
  partido en una sola solicitud, identificando cada asiento por zona, fila y número.
- **FR-002**: El apartado DEBE ser de todo o nada: si algún asiento pedido no está disponible, no se
  aparta ninguno y se informa cuál no estaba disponible.
- **FR-003**: Cada reserva DEBE durar exactamente 5 minutos desde su creación, con la misma hora de
  vencimiento para todos sus asientos. La hora de vencimiento la fija el sistema, no el dispositivo
  del aficionado, y no puede extenderse.
- **FR-004**: El sistema DEBE informar al aficionado la hora exacta de vencimiento de su reserva y
  la hora actual del sistema, para que pueda mostrarse una cuenta regresiva.
- **FR-005**: Mientras una reserva no esté vencida ni confirmada, sus asientos NO DEBEN poder
  apartarse ni comprarse por ningún otro aficionado.
- **FR-006**: Cada reserva DEBE tener como máximo 4 asientos. Un aficionado DEBE tener como máximo
  una reserva activa por partido y como máximo 4 asientos por partido, sumando los de su reserva
  activa y sus entradas compradas. Un pedido que supere cualquiera de estos límites DEBE
  rechazarse indicando el límite que aplica.
- **FR-007**: Un asiento NUNCA DEBE venderse más de una vez, aunque haya miles de solicitudes
  simultáneas por él.
- **FR-008**: Repetir una solicitud de apartado con el mismo identificador de solicitud NO DEBE
  crear una segunda reserva; DEBE devolver el mismo resultado que la primera vez: la misma reserva,
  con sus asientos y su hora de vencimiento. El estado actual de la reserva se consulta aparte
  (FR-018 y FR-019), así que repetir la solicitud nunca muestra como activa una reserva vencida.

**Compra**

- **FR-009**: Solo el dueño de una reserva activa y no vencida DEBE poder comprar sus asientos. NO
  DEBE existir compra sin reserva previa.
- **FR-010**: Al confirmar la compra, el sistema DEBE aceptar la solicitud de inmediato y devolver
  un identificador de compra en estado "en proceso"; el cobro se resuelve después, sin que el
  aficionado espere ni que el pico de demanda sature el sistema.
- **FR-011**: Confirmar más de una vez (doble clic, reintento, otra pestaña) NO DEBE crear dos
  compras ni cobrar dos veces: el mismo identificador de solicitud devuelve la misma compra, y una
  reserva tiene como máximo una compra que no haya sido rechazada.
- **FR-012**: Una compra DEBE confirmarse solo si el cobro fue aprobado y la reserva sigue vigente
  en ese momento. Al confirmarse, los asientos quedan vendidos al aficionado de forma permanente y
  la reserva pasa a "confirmada".
- **FR-013**: Si el cobro se aprueba pero la reserva venció antes de confirmar la compra, la compra
  DEBE terminar "vencida", los asientos NO DEBEN venderse y el cobro DEBE revertirse por completo.
- **FR-014**: Una solicitud de compra sobre una reserva vencida, confirmada o ajena DEBE rechazarse
  de inmediato indicando el motivo.
- **FR-015**: Cuando el proveedor de pagos rechaza el cobro, la compra DEBE quedar "rechazada" y la
  reserva DEBE seguir activa: sus asientos NO DEBEN quedar disponibles para otros aficionados hasta
  que se cumplan los 5 minutos desde la creación de la reserva. Mientras la reserva siga vigente,
  el aficionado PUEDE intentar el pago de nuevo con una nueva compra; si no se confirma a tiempo,
  la reserva vence y sus asientos se liberan según FR-023.
- **FR-016**: Ante una falla temporal del proveedor de pagos, el sistema DEBE reintentar
  automáticamente, con espera creciente entre intentos y un número máximo de reintentos, sin
  cobrar dos veces.
- **FR-017**: Ninguna compra aceptada DEBE perderse ni quedar "en proceso" después del vencimiento
  de su reserva: si no se confirma a tiempo, termina "vencida". Las solicitudes que fallan
  repetidamente DEBEN apartarse para revisión del equipo de operaciones sin bloquear a las demás.

**Consulta de estado**

- **FR-018**: El aficionado DEBE poder consultar en cualquier momento el estado de su compra (en
  proceso, confirmada, rechazada o vencida) y de su reserva (activa, confirmada o vencida), con los
  asientos, el monto, la hora de vencimiento y el motivo de un resultado negativo.
- **FR-019**: El estado mostrado DEBE reflejar el vencimiento en el instante en que ocurre: una
  reserva vencida NUNCA DEBE mostrarse como activa, aunque el proceso que la marca se haya atrasado.
- **FR-020**: El aficionado DEBE poder ver solo sus propias reservas y compras, incluido un listado
  de sus compras en páginas.
- **FR-021**: El administrador DEBE poder consultar cualquier reserva o compra y listarlas en
  páginas, filtrando por partido, estado y aficionado.
- **FR-022**: El administrador NO DEBE poder apartar asientos ni comprar.

**Liberación automática**

- **FR-023**: Al cumplirse 5 minutos sin compra confirmada, la reserva DEBE pasar a "vencida" y sus
  asientos DEBEN quedar disponibles para otros aficionados, sin intervención manual.
- **FR-024**: Los asientos de una reserva vencida DEBEN poder apartarse de nuevo desde el instante
  del vencimiento, aunque el proceso de liberación se atrase o se detenga.
- **FR-025**: Procesar el vencimiento de una reserva más de una vez, o desde dos procesos a la vez,
  DEBE producir el mismo resultado que hacerlo una sola vez.

**Control del tráfico y acceso**

- **FR-026**: La sala de espera (FR-030 a FR-037) regula cuántos aficionados compran a la vez. Si
  aun así la demanda supera la capacidad del sistema (por ejemplo, en el ingreso a la sala o en las
  consultas de posición), el sistema DEBE rechazar de inmediato las solicitudes excedentes con un
  mensaje claro que indique cuándo reintentar, en lugar de degradarse para todos.
- **FR-027**: El sistema DEBE limitar la frecuencia de solicitudes por aficionado para que ningún
  usuario o programa automatizado acapare la capacidad.
- **FR-028**: Toda operación DEBE exigir un usuario autenticado con rol de aficionado o de
  administrador, y DEBE distinguir "no autenticado" de "sin permiso". Un usuario con los dos roles
  se trata como administrador: consulta todo y no aparta ni compra.
- **FR-029**: Todo rechazo DEBE indicar el motivo y qué puede hacer el aficionado: elegir otros
  asientos, reintentar más tarde, apartar de nuevo o esperar su turno.

**Sala de espera virtual**

- **FR-030**: Cada partido DEBE tener una sala de espera virtual. Para apartar asientos, el
  aficionado DEBE estar admitido desde la sala; un aficionado no admitido que intenta apartar DEBE
  ser rechazado indicando que debe esperar su turno y su posición. Comprar y consultar no requieren
  estar admitido: comprar exige una reserva activa propia (FR-009) y consultar está siempre
  permitido.
- **FR-031**: Como máximo 1 000 aficionados DEBEN estar admitidos a la vez en un partido (capacidad
  configurable por partido; 1 000 en el escenario de diseño); los demás esperan en la sala. La
  capacidad NUNCA DEBE superarse, aunque muchos aficionados entren, sean admitidos o terminen su
  turno al mismo tiempo.
- **FR-032**: Los aficionados DEBEN admitirse en estricto orden de llegada a la sala. Cada
  aficionado tiene como máximo un turno vigente (en espera o admitido) por partido: volver a entrar
  devuelve su turno actual, sin crear otro ni perder posición. Un aficionado que ya tiene 4
  entradas del partido NO DEBE poder entrar a la sala.
- **FR-033**: El aficionado DEBE poder consultar en cualquier momento su estado en la sala (en
  espera, admitido o turno terminado, con el motivo) y, mientras espera, su posición en la fila.
  Se entera de su admisión consultando ese estado. Un aficionado NO DEBE poder consultar el turno
  de otro.
- **FR-034**: El aficionado admitido DEBE apartar asientos dentro de los 2 minutos siguientes a su
  admisión; el plazo lo fija el sistema y no puede extenderse. Los intentos de apartado rechazados
  dentro del plazo no terminan el turno. Al vencer el plazo sin reserva, el aficionado NO DEBE
  poder apartar, aunque el proceso que libera lugares se haya atrasado. Con la reserva de 5
  minutos, un turno dura como máximo unos 7 minutos.
- **FR-035**: El turno de un aficionado admitido DEBE terminar, y su lugar quedar libre, cuando:
  vence el plazo de FR-034 sin que haya apartado; la compra de su reserva se confirma; o su reserva
  vence. Un pago rechazado no termina el turno mientras la reserva siga activa. Un aficionado cuyo
  turno terminó PUEDE volver a entrar a la sala, al final de la fila.
- **FR-036**: Cuando un lugar queda libre, el siguiente aficionado en espera DEBE quedar admitido
  sin intervención manual.
- **FR-037**: El administrador DEBE poder consultar, por partido, cuántos aficionados esperan en la
  sala y cuántos están admitidos. El administrador no entra a la sala.

### Entidades clave

- **Partido**: evento para el que se venden entradas; tiene fecha, sede, un conjunto de asientos y
  una sala de espera.
- **Zona**: agrupación de asientos de un partido con un precio por asiento.
- **Asiento**: lugar identificado por zona, fila y número dentro de un partido. Para la venta está
  disponible, apartado (bloqueado por una reserva vigente) o vendido.
- **Aficionado**: usuario que aparta y compra; es dueño de sus turnos en la sala, reservas, compras
  y entradas.
- **Administrador**: usuario que consulta todas las reservas, compras y el estado de las salas; no
  aparta ni compra.
- **Sala de espera**: fila virtual de un partido que limita cuántos aficionados pueden apartar y
  comprar a la vez (capacidad: 1 000 en el escenario de diseño) y ordena a los demás por llegada.
- **Turno**: lugar de un aficionado en la sala de espera de un partido. Tiene hora de llegada y
  estado: en espera, admitido (con hora de admisión y plazo para apartar) o terminado (con el
  motivo: compra confirmada, reserva vencida o plazo para apartar vencido).
- **Reserva**: apartado temporal de 1 a 4 asientos de un partido por un aficionado. Tiene hora de
  creación, hora de vencimiento (5 minutos después) y estado: activa, confirmada, vencida o
  cancelada. La constitución define "cancelada", pero en este alcance no se usa: un pago rechazado
  no cancela la reserva y soltar asientos queda fuera de alcance.
- **Compra**: intento de pagar una reserva. Tiene monto (suma de los precios de los asientos),
  identificador de solicitud y estado: en proceso, confirmada, rechazada o vencida, con el motivo
  del resultado. Una reserva puede tener varias compras rechazadas y como máximo una que no lo sea.
- **Entrada**: asiento vendido a un aficionado como resultado de una compra confirmada; cada asiento
  tiene como máximo una entrada.

## Criterios de éxito *(obligatorio)*

### Resultados medibles

- **SC-001**: Cero asientos vendidos más de una vez en todas las pruebas, incluida una con 1 000
  solicitudes simultáneas por el mismo asiento, que termina con exactamente 1 éxito.
- **SC-002**: El 100 % de las confirmaciones repetidas (doble clic, hasta 10 reintentos de la misma
  solicitud, dos pestañas) producen exactamente una compra y como máximo un cobro.
- **SC-003**: El 100 % de los asientos de reservas vencidas pueden apartarse de nuevo dentro del
  primer segundo posterior al vencimiento, incluso con el proceso de liberación detenido.
- **SC-004**: Cero consultas muestran como "activa" una reserva cuyo tiempo ya venció.
- **SC-005**: El aficionado ve el tiempo restante de su reserva con un desfase máximo de 2 segundos
  respecto de la hora del sistema, aunque el reloj de su dispositivo esté desajustado.
- **SC-006**: Con la carga de diseño (1 000 aficionados admitidos comprando y 199 000 en la sala de
  espera), el 95 % de las solicitudes de apartado reciben una respuesta definitiva (apartado o no
  disponible) en menos de 2 segundos.
- **SC-007**: El sistema confirma al menos 67 asientos por segundo de forma sostenida, el ritmo
  necesario para vender los 40 000 asientos en 10 minutos. El tiempo real de agotamiento depende
  además del ritmo de compra de los aficionados admitidos y de la capacidad de la sala.
- **SC-008**: El 95 % de las compras aceptadas llegan a un estado final (confirmada, rechazada o
  vencida) en menos de 30 segundos, y ninguna sigue "en proceso" después del vencimiento de su
  reserva.
- **SC-009**: Cuando la demanda supera la capacidad, el 100 % de las solicitudes excedentes reciben
  en menos de 1 segundo una respuesta explícita de "reintente más tarde", el servicio responde
  durante todo el pico y menos del 1 % de las solicitudes aceptadas termina en un error inesperado.
- **SC-010**: El 100 % de los intentos de ver, comprar o modificar reservas, compras o turnos
  ajenos son rechazados.
- **SC-011**: El 100 % de las compras aceptadas terminan en un estado final visible para el
  aficionado; ninguna se pierde.
- **SC-012**: El 100 % de los rechazos indican al aficionado el motivo y el siguiente paso posible.
- **SC-013**: En ningún momento hay más aficionados admitidos que la capacidad de la sala, incluida
  una prueba con muchos ingresos y fines de turno simultáneos; el 100 % de los intentos de apartar
  sin estar admitido son rechazados.
- **SC-014**: El 100 % de las admisiones respetan el orden de llegada: ningún aficionado es admitido
  antes que otro que llegó primero y sigue esperando.
- **SC-015**: Cuando se libera un lugar, el siguiente aficionado de la fila queda admitido en menos
  de 5 segundos.
- **SC-016**: Con 199 000 aficionados esperando, el 95 % de las consultas de posición responden en
  menos de 1 segundo, y la posición de un aficionado en espera nunca aumenta.

## Supuestos

- La duración de la reserva (5 minutos, sin extensiones) y la regla de que una compra solo se
  confirma antes del vencimiento vienen fijadas por la constitución del proyecto.
- Los partidos, zonas, asientos y precios se cargan previamente como datos iniciales; administrar
  ese catálogo queda fuera de alcance.
- El aficionado elige sus asientos por zona, fila y número a partir del mapa publicado por el
  organizador; consultar qué asientos siguen disponibles y ver la lista de partidos (opcionales del
  caso) quedan fuera de alcance y se documentan como siguiente paso.
- Soltar asientos apartados antes del vencimiento (opcional del caso) queda fuera de alcance. Si se
  implementa, sigue la constitución: cancelar no libera los asientos antes del vencimiento.
- El límite de 4 asientos aplica por aficionado y partido, sumando reserva activa y entradas
  compradas, para que nadie acumule más asientos volviendo a la fila de la sala.
- Los precios están en una sola moneda y el monto de una compra es la suma de los precios de sus
  asientos.
- El cobro lo realiza un proveedor de pagos externo, simulado en este alcance, que puede aprobar,
  rechazar, fallar de forma temporal o responder tarde, y que permite revertir un cobro aprobado.
- La identidad del aficionado y del administrador la emite un proveedor de identidad (simulado en
  local); el registro de usuarios queda fuera de alcance.
- Emitir la entrada consiste en registrar el asiento vendido a nombre del aficionado; enviarla por
  correo o generar un código QR queda fuera de alcance.
- El aficionado se entera del resultado de su compra y de su admisión consultando el estado; las
  notificaciones (correo, push) quedan fuera de alcance.
- La sala de espera admite por orden de llegada. Su capacidad se configura por partido (1 000 en
  el escenario de diseño) para poder probarla a escala reducida.
- La venta se considera abierta durante todo el alcance; programar la hora de apertura y cierre, y
  una fila previa a la apertura con orden aleatorio, quedan fuera de alcance.
- Con 1 000 aficionados comprando a la vez, agotar los 40 000 asientos puede tomar más de 10
  minutos, porque depende del ritmo de compra de las personas; el sistema se dimensiona para el
  ritmo de SC-007.
- Los volúmenes (200 000 aficionados, 40 000 asientos, 10 minutos, 1 000 admitidos a la vez) son
  supuestos de diseño: se verifican con un análisis de capacidad y pruebas a escala reducida, no
  con una prueba de carga real.
- El frontend es opcional; todas las funcionalidades deben poder usarse sin él.
