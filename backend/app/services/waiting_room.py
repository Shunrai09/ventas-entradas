"""Sala de espera virtual (Principio IX; research R1 a R8).

- Ingresar inserta un turno con un queue_number de la secuencia global; nunca toca la sala.
- Solo el ciclo de admisión aumenta la ocupación, con la fila de la sala bloqueada: la capacidad
  nunca se supera (SC-013) y se respeta el orden de llegada (SC-014).
- El acceso se exige en services/reservations.py con verify_access_for_hold(), dentro de la
  transacción que aparta.
- Ninguna función escribe en reservations ni bloquea filas de asientos o de reservas.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from aws_lambda_powertools.metrics import MetricUnit

from app.config import Settings, get_settings
from app.db import Conn, transaction
from app.observability import emit_metric, logger
from app.problems import ProblemError
from app.repositories import matches as matches_repo
from app.repositories import reservations as reservations_repo
from app.repositories import tickets as tickets_repo
from app.repositories import turns as turns_repo
from app.repositories import waiting_rooms as rooms_repo
from app.schemas.common import decode_cursor, encode_cursor
from app.schemas.turns import RoomSummary, TurnAdminItem, TurnPage, TurnReceipt, TurnStatus
from app.services import idempotency
from app.services.idempotency import StoredResponse

MAX_TICKETS_PER_FAN = 4
JOIN_OPERATION = "POST /v1/matches/{matchId}/turns"

_last_admission_success: float | None = None


# --- Políticas puras ------------------------------------------------------------------------------


def position(queue_number: int, admitted_watermark: int) -> int:
    """max(1, queue_number − admitted_watermark): O(1) y nunca aumenta (research R3)."""
    return max(1, queue_number - admitted_watermark)


def retry_after_seconds(pos: int, settings: Settings | None = None) -> int:
    s = settings or get_settings()
    if pos <= s.poll_near_position:
        return s.poll_near_seconds
    if pos <= s.poll_mid_position:
        return s.poll_mid_seconds
    return s.poll_far_seconds


def project_state(state: str, pending_end_reason: str | None) -> tuple[str, str | None]:
    """Estado visible del turno: un admitido cuya ocupación acabó se muestra ENDED (CHK018).

    pending_end_reason lo calcula el SQL con now(): ACCESS_EXPIRED (acceso vencido sin reserva),
    PURCHASED (reserva confirmada) o RESERVATION_EXPIRED (reserva vencida).
    """
    if state == "ADMITTED" and pending_end_reason is not None:
        return "ENDED", pending_end_reason
    return state, None


@dataclass
class TurnView:
    turn_id: UUID
    match_id: UUID
    user_id: str
    queue_number: int
    state: str
    ended_reason: str | None
    position: int | None
    access_expires_at: Any
    reservation_id: UUID | None
    access_valid: bool
    joined_at: Any
    server_time: Any
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def url(self) -> str:
        return turn_url(self.match_id, self.turn_id)


def turn_url(match_id: UUID, turn_id: UUID) -> str:
    return f"/v1/matches/{match_id}/turns/{turn_id}"


def _view(row: dict[str, Any]) -> TurnView:
    state, reason = project_state(row["state"], row["pending_end_reason"])
    if row["state"] == "ENDED":
        reason = row["ended_reason"]
    pos = position(row["queue_number"], row["admitted_watermark"]) if state == "WAITING" else None
    return TurnView(
        turn_id=row["id"],
        match_id=row["match_id"],
        user_id=row["user_id"],
        queue_number=row["queue_number"],
        state=state,
        ended_reason=reason,
        position=pos,
        access_expires_at=row["access_expires_at"],
        reservation_id=row["reservation_id"],
        access_valid=bool(row["access_valid"]),
        joined_at=row["joined_at"],
        server_time=row["server_time"],
    )


def _status(view: TurnView) -> TurnStatus:
    retry = retry_after_seconds(view.position) if view.position is not None else None
    reservation_url = (
        f"/v1/reservations/{view.reservation_id}"
        if view.reservation_id is not None and view.state in ("ADMITTED", "ENDED")
        else None
    )
    return TurnStatus(
        turn_id=view.turn_id,
        match_id=view.match_id,
        queue_number=view.queue_number,
        joined_at=view.joined_at,
        state=view.state,  # type: ignore[arg-type]
        position=view.position,
        access_expires_at=view.access_expires_at if view.state == "ADMITTED" else None,
        reservation_url=reservation_url,
        ended_reason=view.ended_reason,  # type: ignore[arg-type]
        retry_after_seconds=retry,
        server_time=view.server_time,
    )


# --- Salas ---------------------------------------------------------------------------------------


def create_room(
    match_id: UUID, capacity: int | None = None, access_ttl_seconds: int | None = None
) -> None:
    """Crea la sala con los valores por defecto de la configuración si no se indican."""
    settings = get_settings()
    with transaction("worker") as conn:
        rooms_repo.create(
            conn,
            match_id,
            capacity or settings.waiting_room_default_capacity,
            access_ttl_seconds or settings.waiting_room_access_ttl_seconds,
        )


# --- Ingreso -------------------------------------------------------------------------------------


@dataclass
class JoinResult:
    response: StoredResponse
    retry_after: int


def join(*, match_id: UUID, user_id: str, key: str, path: str) -> JoinResult:
    """Ingresa a la sala o devuelve el turno vigente (research R6)."""
    with transaction("api") as conn:
        replay = idempotency.begin(
            conn, user_id=user_id, key=key, operation=JOIN_OPERATION, path=path, body={}
        )
        if replay is not None:
            emit_metric("TurnsJoinDuplicate")
            return JoinResult(replay, _retry_after_for(conn, replay.body.get("turn_id")))
        if rooms_repo.get(conn, match_id) is None or not matches_repo.exists(conn, match_id):
            raise ProblemError("not-found", detail="El partido o su sala de espera no existen.")
        # Fin diferido del turno propio cuya ocupación ya terminó por tiempo.
        turns_repo.end_finished(conn, match_id, user_id)
        current = turns_repo.find_current(conn, match_id, user_id)
        status = 200
        if current is None:
            count = tickets_repo.count_for(conn, user_id, match_id)
            if count >= MAX_TICKETS_PER_FAN:
                raise ProblemError(
                    "ticket-limit-reached",
                    detail="Ya tiene el máximo de 4 entradas de este partido.",
                    extensions={"limit": MAX_TICKETS_PER_FAN, "current": count},
                )
            inserted = turns_repo.insert(conn, match_id, user_id)
            if inserted is not None:
                status = 201
                current = turns_repo.get(conn, inserted["id"])
            else:
                # Otra pestaña creó el turno a la vez: se devuelve ese.
                current = turns_repo.find_current(conn, match_id, user_id)
        if current is None:
            raise ProblemError("idempotency-key-in-progress", headers={"Retry-After": "1"})
        view = _view(dict(current))
        receipt = TurnReceipt(
            turn_id=view.turn_id,
            match_id=view.match_id,
            queue_number=view.queue_number,
            joined_at=view.joined_at,
        )
        response = idempotency.finish(
            conn,
            user_id=user_id,
            key=key,
            response=StoredResponse(
                status=status, location=view.url, body=receipt.model_dump(mode="json")
            ),
        )
        retry = retry_after_seconds(view.position) if view.position else 0
    emit_metric("TurnsJoined" if status == 201 else "TurnsJoinDuplicate")
    return JoinResult(response, retry)


def _retry_after_for(conn: Conn, turn_id: Any) -> int:
    if not turn_id:
        return 0
    row = turns_repo.get(conn, UUID(str(turn_id)))
    if row is None:
        return 0
    view = _view(dict(row))
    return retry_after_seconds(view.position) if view.position else 0


# --- Consultas -----------------------------------------------------------------------------------


def get_turn(*, match_id: UUID, turn_id: UUID, user_id: str) -> TurnStatus:
    """Estado del turno, solo para su dueño (CHK029)."""
    with transaction("api") as conn:
        row = turns_repo.get(conn, turn_id)
    if row is None or row["match_id"] != match_id:
        raise ProblemError("not-found", detail="El turno no existe.")
    if row["user_id"] != user_id:
        raise ProblemError("forbidden", detail="El turno no pertenece al usuario.")
    return _status(_view(dict(row)))


def list_turns(*, match_id: UUID, state: str | None, cursor: str | None, limit: int) -> TurnPage:
    after = decode_cursor(cursor, ("q",))
    after_queue = int(after["q"]) if after else None
    with transaction("api") as conn:
        room = rooms_repo.get(conn, match_id)
        if room is None:
            raise ProblemError("not-found", detail="El partido o su sala de espera no existen.")
        counts = turns_repo.summary(conn, match_id)
        rows = turns_repo.list_admin(
            conn, match_id, state=state, after_queue=after_queue, limit=limit
        )
    has_more = len(rows) > limit
    rows = rows[:limit]
    items = []
    for row in rows:
        view = _view(dict(row))
        items.append(TurnAdminItem(**_status(view).model_dump(), user_id=view.user_id))
    next_cursor = encode_cursor({"q": rows[-1]["queue_number"]}) if has_more and rows else None
    return TurnPage(
        summary=RoomSummary(
            capacity=room["capacity"],
            waiting_count=counts["waiting_count"],
            admitted_count=counts["admitted_count"],
            admitted_watermark=room["admitted_watermark"],
        ),
        items=items,
        next_cursor=next_cursor,
    )


# --- Acceso para apartar -------------------------------------------------------------------------


def verify_access_for_hold(conn: Conn, match_id: UUID, user_id: str) -> UUID:
    """Bloquea el turno vigente y exige un acceso vigente (research R5). Devuelve el turno.

    Sin acceso vigente lanza 403 waiting-room-access-required, aunque el aficionado tenga una
    reserva activa (Principios V y IX).
    """
    row = turns_repo.lock_current(conn, match_id, user_id)
    if row is not None:
        view = _view(dict(row))
        if view.state == "ADMITTED" and view.access_valid:
            return view.turn_id
    else:
        view = None
    emit_metric("AccessDenied403")
    live_reservation = reservations_repo.find_live(conn, user_id, match_id)
    raise ProblemError(
        "waiting-room-access-required",
        detail=(
            "Para apartar se necesita un acceso vigente de la sala de espera. "
            "Ingrese a la sala o espere su turno."
        ),
        extensions={
            "turn_state": view.state if view else None,
            "position": view.position if view else None,
            "turn_url": view.url if view else None,
            "join_url": f"/v1/matches/{match_id}/turns",
            "reservation_url": (
                f"/v1/reservations/{live_reservation}" if live_reservation else None
            ),
        },
    )


def link_reservation(conn: Conn, turn_id: UUID, reservation_id: UUID) -> None:
    turns_repo.link_reservation(conn, turn_id, reservation_id)


# --- Ciclo de admisión ---------------------------------------------------------------------------


@dataclass
class AdmissionResult:
    match_id: UUID
    capacity: int
    ended: dict[str, int]
    admitted: int
    occupied: int
    waiting: int


def run_admission_cycle(match_id: UUID) -> AdmissionResult | None:
    """Un ciclo de admisión en una transacción con la sala bloqueada (research R4)."""
    global _last_admission_success
    started = time.perf_counter()
    with transaction("worker") as conn:
        room = rooms_repo.lock(conn, match_id)
        if room is None:
            return None
        ended_rows = turns_repo.end_finished(conn, match_id)
        occupied = turns_repo.count_admitted(conn, match_id)
        free = max(0, int(room["capacity"]) - occupied)
        admitted_rows = (
            turns_repo.admit_next(conn, match_id, free, int(room["access_ttl_seconds"]))
            if free
            else []
        )
        if admitted_rows:
            rooms_repo.advance_watermark(
                conn, match_id, max(int(r["queue_number"]) for r in admitted_rows)
            )
        waiting = turns_repo.count_waiting(conn, match_id)
    ended: dict[str, int] = {}
    for r in ended_rows:
        ended[r["ended_reason"]] = ended.get(r["ended_reason"], 0) + 1
    result = AdmissionResult(
        match_id=match_id,
        capacity=int(room["capacity"]),
        ended=ended,
        admitted=len(admitted_rows),
        occupied=occupied + len(admitted_rows),
        waiting=waiting,
    )
    _last_admission_success = time.monotonic()
    dims = {"match_id": str(match_id)}
    emit_metric("AdmissionsPerCycle", result.admitted, dimensions=dims)
    emit_metric("TurnsAdmitted", result.occupied, dimensions=dims)
    emit_metric("TurnsWaiting", result.waiting, dimensions=dims)
    emit_metric("RoomCapacity", result.capacity, dimensions=dims)
    for reason, count in ended.items():
        emit_metric("TurnsEnded", count, dimensions={**dims, "reason": reason})
    if ended.get("ACCESS_EXPIRED"):
        emit_metric("AccessExpiredUnused", ended["ACCESS_EXPIRED"], dimensions=dims)
    if admitted_rows:
        emit_metric(
            "WaitTimeSeconds",
            max(float(r["wait_seconds"]) for r in admitted_rows),
            MetricUnit.Seconds,
            dimensions=dims,
        )
    emit_metric(
        "AdmissionCycleDurationMs",
        (time.perf_counter() - started) * 1000,
        MetricUnit.Milliseconds,
        dimensions=dims,
    )
    if result.admitted or ended:
        logger.info(
            "Ciclo de admisión",
            extra={
                "match_id": str(match_id),
                "admitted": result.admitted,
                "ended": ended,
                "occupied": result.occupied,
                "waiting": result.waiting,
            },
        )
    return result


def run_all_admission_cycles() -> list[AdmissionResult]:
    with transaction("worker") as conn:
        match_ids = rooms_repo.all_match_ids(conn)
    results = []
    for match_id in match_ids:
        result = run_admission_cycle(match_id)
        if result is not None:
            results.append(result)
    return results


def report_admission_age() -> None:
    """Segundos desde el último ciclo exitoso en este proceso (alarma de admisión detenida)."""
    if _last_admission_success is None:
        return
    emit_metric(
        "AdmissionLastSuccessAge",
        time.monotonic() - _last_admission_success,
        MetricUnit.Seconds,
    )
