# Checklist de concurrencia, idempotencia, vencimiento y seguridad: Venta de entradas para un partido del Mundial

**Propósito**: Evaluar la calidad de los requisitos (completitud, claridad, consistencia y
medibilidad) sobre concurrencia, idempotencia, vencimiento y seguridad (401 frente a 403 y acceso
solo del dueño), y señalar los requisitos que no se pueden medir.
**Creada**: 2026-12-11
**Funcionalidad**: [spec.md](../spec.md) (contrastada con la constitución v1.1.0)

**Nota**: Checklist personalizada, generada por `/speckit-checklist` a partir de la spec y la
constitución. Todavía no existen `plan.md` ni `tasks.md`.
**Responsable de la revisión**: esta checklist es un artefacto de revisión de la calidad de los
requisitos, a cargo de quien revisa. Marca un ítem `[x]` solo cuando quien revisa determine que el
criterio de calidad del requisito se cumple.
**Significado de las marcas**: `[x]` significa que el criterio se revisó y se cumple en cuanto a la
calidad del requisito. No significa que la implementación esté terminada.

## Concurrencia

- [ ] CHK001 ¿Se define el resultado cuando el mismo aficionado intenta apartar desde dos pestañas a la vez con identificadores de solicitud distintos: exactamente una reserva, y qué respuesta recibe la otra solicitud? [Coverage, Spec §FR-006, Casos borde]
- [ ] CHK002 ¿Se especifica qué respuesta recibe la segunda confirmación de compra enviada con otro identificador de solicitud (otra pestaña): la compra existente o un rechazo con motivo? La Historia 2 esc. 3 solo dice que existe una sola compra. [Gap, Spec §FR-011, Historia 2 esc. 3]
- [ ] CHK003 ¿El requisito de todo o nada define el resultado cuando dos solicitudes simultáneas se disputan asientos que se superponen solo en parte, de modo que ninguna gane una parte de los asientos? [Clarity, Spec §FR-002]
- [ ] CHK004 ¿Está definido "orden de llegada": en qué momento se considera que un aficionado llegó y cómo se desempatan llegadas simultáneas, de modo que SC-014 se pueda verificar? [Ambiguity, Spec §FR-032, SC-014]
- [ ] CHK005 ¿Se especifica qué pasa en la frontera exacta del vencimiento? Por ejemplo, ¿una reserva sigue vigente en su hora exacta de vencimiento? Aplica cuando el cobro aprobado y el vencimiento ocurren en el mismo instante, y al apartar en el segundo exacto en que vence el plazo de 2 minutos del turno. [Clarity, Spec §FR-012, FR-013, FR-034]
- [ ] CHK006 ¿Se define qué ocurre si el proceso que admite aficionados se detiene por completo (hay lugares libres pero nadie es admitido)? ¿Se exige un tiempo máximo o una recuperación, como existe para el vencimiento de reservas? [Gap, Recovery, Spec §FR-036, SC-015, FR-024]

## Idempotencia

- [ ] CHK007 ¿Es consistente FR-008 ("devolver el mismo resultado que la primera vez") con FR-019 y SC-004 cuando la repetición llega después del vencimiento y el resultado original mostraba la reserva como activa? [Conflict, Spec §FR-008, FR-019, SC-004]
- [ ] CHK008 ¿Está definido qué significa "el mismo resultado": la misma respuesta completa, la misma reserva con su estado actual o solo el mismo identificador? FR-008 dice "mismo resultado" y la Historia 1 esc. 5 dice "la misma reserva". [Ambiguity, Consistency, Spec §FR-008, Historia 1 esc. 5]
- [ ] CHK009 ¿El rechazo de un identificador de solicitud repetido con datos distintos figura como requisito funcional, o solo aparece en Casos borde? [Completeness, Spec §Casos borde, FR-008, FR-011]
- [ ] CHK010 ¿Se especifica que un identificador de solicitud solo se compara con solicitudes del mismo aficionado, de modo que repetir el identificador que usó otra persona nunca devuelva su reserva o su compra? [Gap, Security, Spec §FR-008, FR-011]
- [ ] CHK011 ¿Se define durante cuánto tiempo el sistema reconoce una solicitud repetida, y qué ocurre después de ese plazo? [Gap, Measurability, Spec §FR-008, FR-011]
- [ ] CHK012 ¿Se define qué ocurre si la repetición llega mientras la primera solicitud todavía se está procesando? [Gap, Spec §FR-008, FR-011]
- [ ] CHK013 ¿Se especifica si un rechazo (por ejemplo, un asiento no disponible) también se recuerda ante una repetición con el mismo identificador, o si la repetición vuelve a intentar la operación? [Ambiguity, Spec §FR-008]
- [ ] CHK014 ¿Se exige que la reversión de un cobro también sea idempotente, es decir, que repetirla no devuelva el dinero dos veces? [Gap, Spec §FR-013, Casos borde]
- [ ] CHK015 ¿Es medible "como máximo un cobro" en SC-002? ¿Se indica dónde y cómo se cuentan los cobros, por ejemplo en los registros del proveedor de pagos? [Measurability, Spec §SC-002]
- [ ] CHK016 ¿Ingresar a la sala con reintentos o desde dos pestañas tiene el mismo tratamiento explícito del identificador de solicitud que apartar y comprar, o solo la regla de "un turno vigente"? [Consistency, Spec §FR-032, FR-008]

## Vencimiento

- [ ] CHK017 ¿Se define con qué tolerancia se mide "exactamente 5 minutos" y desde qué instante cuenta la creación: la recepción de la solicitud o el registro de la reserva? [Clarity, Measurability, Spec §FR-003, Historia 1 esc. 1]
- [ ] CHK018 ¿Existe para el turno de la sala un requisito equivalente a FR-019, es decir, que un turno con el plazo vencido nunca se muestre como admitido aunque el proceso se atrase? [Gap, Consistency, Spec §FR-019, FR-033, FR-034]
- [ ] CHK019 ¿Se cuantifica en cuánto tiempo debe completarse la reversión del cobro de una compra vencida? [Measurability, Spec §FR-013]
- [ ] CHK020 ¿Se define qué ve el aficionado sobre la reversión (pendiente o completada) cuando consulta su compra? [Gap, Spec §FR-013, FR-018]
- [ ] CHK021 ¿Se definen requisitos para cuando la reversión de un cobro falla repetidamente: revisión del equipo de operaciones y estado visible para el aficionado? [Gap, Exception Flow, Spec §FR-013, FR-017]
- [ ] CHK022 ¿Se especifica qué pasa si las credenciales del aficionado vencen mientras su reserva sigue activa? ¿Conserva la reserva y puede pagar cuando vuelve a autenticarse dentro de los 5 minutos? [Edge Case, Gap, Spec §FR-028, FR-009]

## Seguridad: 401 frente a 403

- [ ] CHK023 ¿Se enumeran los casos de "no autenticado" (sin credenciales, credenciales inválidas o vencidas) y los de "sin permiso" (rol incorrecto, no ser el dueño, no estar admitido)? [Clarity, Spec §FR-028]
- [ ] CHK024 ¿Se clasifica como "sin permiso" el rechazo por no estar admitido desde la sala, como exige la constitución, o queda como un rechazo de negocio distinto? [Ambiguity, Consistency, Spec §FR-030, FR-028, Constitución §V y §IX]
- [ ] CHK025 ¿Se documentan las excepciones a la autenticación obligatoria, por ejemplo la comprobación de salud del servicio, dado que FR-028 dice "toda operación"? [Consistency, Spec §FR-028, Constitución §V]
- [ ] CHK026 ¿Se define si un usuario puede tener los roles de aficionado y administrador a la vez y, en ese caso, si puede comprar? [Ambiguity, Spec §FR-022, FR-028, Supuestos]
- [ ] CHK027 ¿Es consistente "todo rechazo indica el motivo" con "sin revelar sus datos" en los rechazos por falta de permiso? ¿Está acotada la información que puede dar un rechazo de seguridad? [Consistency, Spec §FR-029, Historia 3 esc. 4]

## Seguridad: acceso solo del dueño

- [ ] CHK028 ¿Se define si intentar acceder a un recurso ajeno debe responderse distinto que intentar acceder a uno inexistente, sabiendo que la diferencia revela que el recurso existe? [Ambiguity, Security, Spec §Historia 3 esc. 4, FR-020]
- [ ] CHK029 ¿La regla de acceso solo del dueño cubre explícitamente los turnos de la sala de espera, además de las reservas y las compras? [Coverage, Gap, Spec §FR-033, SC-010]
- [ ] CHK030 SC-010 menciona "modificar reservas o compras ajenas", pero la spec no define ninguna operación de modificación. ¿Sobra el término o falta una operación? [Consistency, Spec §SC-010]
- [ ] CHK031 ¿Está acotado qué puede ver el administrador de los turnos: solo conteos, como dice FR-037, o también turnos individuales, como sugiere "consulta todo" en la entrada? [Clarity, Spec §FR-037, FR-021, Entrada]
- [ ] CHK032 ¿Se definen requisitos para no exponer datos de pago en las consultas de compras, tanto al dueño como al administrador? [Gap, Security, Spec §FR-018, FR-021]
- [ ] CHK033 ¿Está documentado el supuesto de que cada persona tiene una sola cuenta, del que dependen el tope de 4 asientos y el turno único por aficionado? [Assumption, Spec §FR-006, FR-032, Supuestos]

## Medibilidad: requisitos que hoy no se pueden medir

- [ ] CHK034 ¿Está cuantificado "limitar la frecuencia de solicitudes por aficionado" con un umbral y un criterio de éxito? Hoy no tiene cifra ni un SC asociado. [Measurability, Spec §FR-027]
- [ ] CHK035 ¿Está definido cuándo la demanda "supera la capacidad del sistema" y qué es un "mensaje claro"? [Measurability, Spec §FR-026]
- [ ] CHK036 ¿Se cuantifican "de inmediato" y "sin que el aficionado espere" en la aceptación de la compra y en los rechazos, con un tiempo máximo como el que SC-006 fija para apartar? [Measurability, Spec §FR-010, FR-014, Historia 2 esc. 1]
- [ ] CHK037 ¿Se cuantifican "espera creciente", "número máximo de reintentos", "fallan repetidamente" y "un número limitado de veces", o se remiten explícitamente a los valores de la constitución? [Measurability, Spec §FR-016, FR-017, Casos borde]
- [ ] CHK038 ¿Es verificable "el servicio responde durante todo el pico": qué se mide y con qué umbral? [Measurability, Spec §SC-009]
- [ ] CHK039 ¿Se pueden verificar SC-006, SC-007 y SC-009, medidos "con la carga de diseño", si los Supuestos descartan una prueba de carga real? ¿Se define el método de verificación (análisis de capacidad más prueba a escala reducida) y el criterio de aprobación? [Measurability, Conflict, Spec §SC-006, SC-007, SC-009, Supuestos]
- [ ] CHK040 ¿Es medible SC-005 (desfase máximo de 2 s en lo que ve el aficionado) si el frontend es opcional? ¿Se mide en la respuesta del sistema, que incluye la hora del sistema, o en una pantalla? [Measurability, Spec §SC-005, FR-004, Supuestos]
- [ ] CHK041 ¿Está cuantificado "miles de solicitudes simultáneas" en FR-007, o la única cifra verificable es la de SC-001 (1 000)? [Measurability, Spec §FR-007, SC-001]

## Notas

- Marca los ítems `[x]` solo después de que la revisión confirme que el criterio de calidad del
  requisito se cumple.
- Deja sin marcar los ítems que todavía necesitan aclaración, corrección o evaluación.
- `/speckit-implement` lee el estado de esta checklist como condición para avanzar y no debe
  modificar las marcas.
- `checklists/requirements.md` tiene su propio ciclo de vida, que mantienen `/speckit-specify` y
  `/speckit-clarify`.
- Requisitos que hoy no se pueden medir (CHK034 a CHK041): FR-007 ("miles"), FR-010 y FR-014 ("de
  inmediato"), FR-016 y FR-017 ("espera creciente", "repetidamente"), FR-026 ("supera la
  capacidad", "mensaje claro"), FR-027 (sin umbral), SC-005 (punto de medición), SC-006, SC-007 y
  SC-009 (método con la carga de diseño) y SC-009 ("responde durante todo el pico"). También
  FR-003 ("exactamente", sin tolerancia; CHK017), FR-013 (sin plazo de reversión; CHK019) y la
  ventana de idempotencia (CHK011).
- Conflictos que conviene resolver antes del plan: CHK007 (FR-008 frente a FR-019) y CHK024 (cómo
  se clasifica el rechazo por no estar admitido).
