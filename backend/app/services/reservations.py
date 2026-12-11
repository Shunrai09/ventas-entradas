"""Apartar asientos y consultar reservas (US1, US3, US4; research R5 y R9).

La duración de la reserva es una constante (Principio II): no es configuración.
"""

from __future__ import annotations

import time
from collections import defaultdict
from decimal import Decimal
from typing import Any
from uuid import UUID

from aws_lambda_powertools.metrics import MetricUnit

from app.db import transaction
from app.observability import emit_metric, logger
from app.problems import ProblemError
from app.repositories import matches as matches_repo
from app.repositories import purchases as purchases_repo
from app.repositories import reservations as repo
from app.repositories import seats as seats_repo
from app.repositories import tickets as tickets_repo
from app.repositories.errors import UniqueConflict
from app.schemas.common import decode_cursor, encode_cursor, parse_ts
from app.schemas.reservations import (
    HoldRequest,
    PurchaseLink,
    ReservationPage,
    ReservationReceipt,
    ReservationStatus,
    SeatOut,
)
from app.security import User, ensure_owner_or_admin
from app.services import idempotency, waiting_room
from app.services.idempotency import StoredResponse

RESERVATION_TTL_SECONDS = 300
MAX_TICKETS_PER_FAN = 4
HOLD_OPERATION = "POST /v1/matches/{matchId}/reservations"
EXPIRY_BATCH = 500


def reservation_url(reservation_id: UUID | str) -> str:
    return f"/v1/reservations/{reservation_id}"


def _seat_out(r: Any) -> SeatOut:
    return SeatOut(zone=r["zone"], row=r["row_label"], number=r["seat_number"], price=r["price"])


def _seat_label(zone: str, row: str, number: int) -> dict[str, Any]:
    return {"zone": zone, "row": row, "number": number}


def hold_seats(
    *, user: User, match_id: UUID, request: HoldRequest, key: str, path: str
) -> StoredResponse:
    """Aparta de 1 a 4 asientos, todo o nada, en una transacción (research R9)."""
    started = time.perf_counter()
    refs = [(s.zone, s.row, s.number) for s in request.seats]
    try:
        with transaction("api") as conn:
            # 1. Idempotencia.
            replay = idempotency.begin(
                conn,
                user_id=user.sub,
                key=key,
                operation=HOLD_OPERATION,
                path=path,
                body=request.model_dump(mode="json"),
            )
            if replay is not None:
                return replay
            if not matches_repo.exists(conn, match_id):
                raise ProblemError("not-found", detail="El partido no existe.")
            # 2. Acceso vigente desde la sala (bloquea el turno).
            turn_id = waiting_room.verify_access_for_hold(conn, match_id, user.sub)
            # 3. Reserva activa propia: vencimiento diferido o 409.
            active = repo.find_active_for_update(conn, user.sub, match_id)
            if active is not None:
                if active["expired"]:
                    repo.expire(conn, active["id"])
                    seats_repo.release_expired_of(conn, active["id"])
                else:
                    raise ProblemError(
                        "active-reservation-exists",
                        detail="Ya tiene una reserva activa en este partido.",
                        extensions={"reservation_url": reservation_url(active["id"])},
                    )
            # 4. Tope de 4 entradas por aficionado y partido.
            current = tickets_repo.count_for(conn, user.sub, match_id)
            if current + len(refs) > MAX_TICKETS_PER_FAN:
                raise ProblemError(
                    "ticket-limit-exceeded",
                    detail="Con este pedido superaría el máximo de 4 entradas del partido.",
                    extensions={"limit": MAX_TICKETS_PER_FAN, "current": current},
                )
            # 5. Resolver y bloquear con NOWAIT, en orden de id.
            found = seats_repo.resolve(conn, match_id, refs)
            by_ref = {(r["zone"], r["row_label"], r["seat_number"]): r for r in found}
            unknown = [_seat_label(*ref) for ref in refs if ref not in by_ref]
            if unknown:
                raise ProblemError(
                    "not-found",
                    detail="Algún asiento no existe en este partido.",
                    extensions={"unknown_seats": unknown},
                )
            availability, busy = seats_repo.lock_nowait(conn, [r["id"] for r in found])
            # 6. Disponibilidad calculada con now() en el SQL.
            unavailable = [
                _seat_label(r["zone"], r["row_label"], r["seat_number"])
                for r in found
                if r["id"] in busy or not availability.get(r["id"], False)
            ]
            if unavailable:
                raise ProblemError(
                    "seat-unavailable",
                    detail="Algún asiento ya está apartado, vendido o en disputa.",
                    extensions={"unavailable_seats": unavailable},
                )
            # 7. Reserva con expires_at = now() + 300 s en el mismo INSERT.
            reservation = repo.insert(
                conn, match_id=match_id, user_id=user.sub, ttl_seconds=RESERVATION_TTL_SECONDS
            )
            ordered = sorted(found, key=lambda r: r["id"])
            repo.insert_seats(
                conn, reservation["id"], [(r["id"], Decimal(r["price"])) for r in ordered]
            )
            # 8. Asientos HELD y la reserva vinculada al turno (la reserva no conoce al turno).
            seats_repo.hold(
                conn, [r["id"] for r in ordered], reservation["id"], reservation["expires_at"]
            )
            waiting_room.link_reservation(conn, turn_id, reservation["id"])
            receipt = ReservationReceipt(
                reservation_id=reservation["id"],
                match_id=match_id,
                seats=[_seat_out(r) for r in ordered],
                amount=sum((Decimal(r["price"]) for r in ordered), Decimal(0)),
                created_at=reservation["created_at"],
                expires_at=reservation["expires_at"],
            )
            response = idempotency.finish(
                conn,
                user_id=user.sub,
                key=key,
                response=StoredResponse(
                    status=201,
                    location=reservation_url(reservation["id"]),
                    body=receipt.model_dump(mode="json"),
                ),
            )
    except UniqueConflict as exc:
        # Última garantía: el UNIQUE parcial de una reserva activa por aficionado y partido.
        raise ProblemError(
            "active-reservation-exists",
            detail="Ya tiene una reserva activa en este partido.",
            extensions={"reservation_url": None},
        ) from exc
    except ProblemError as exc:
        if exc.code == "seat-unavailable":
            emit_metric("SeatConflicts409")
        raise
    emit_metric("ReservationsCreated")
    emit_metric("HoldLatencyMs", (time.perf_counter() - started) * 1000, MetricUnit.Milliseconds)
    logger.info(
        "Reserva creada",
        extra={"reservation_id": str(receipt.reservation_id), "seats": len(ordered)},
    )
    return response


# --- Consultas (US3) -----------------------------------------------------------------------------


def _status_models(conn: Any, rows: list[Any]) -> list[ReservationStatus]:
    ids = [r["id"] for r in rows]
    seats_by: dict[UUID, list[SeatOut]] = defaultdict(list)
    for s in seats_repo.of_reservations(conn, ids) if ids else []:
        seats_by[s["reservation_id"]].append(
            SeatOut(zone=s["zone"], row=s["row_label"], number=s["seat_number"], price=s["price"])
        )
    result = []
    for r in rows:
        purchases = [
            PurchaseLink(purchase_id=p["id"], status=p["status"], url=f"/v1/purchases/{p['id']}")
            for p in purchases_repo.of_reservation(conn, r["id"])
        ]
        result.append(
            ReservationStatus(
                reservation_id=r["id"],
                match_id=r["match_id"],
                user_id=r["user_id"],
                status=r["status"],
                seats=seats_by[r["id"]],
                amount=r["amount"],
                created_at=r["created_at"],
                expires_at=r["expires_at"],
                purchases=purchases,
                server_time=r["server_time"],
            )
        )
    return result


def get_reservation(*, user: User, reservation_id: UUID) -> ReservationStatus:
    with transaction("api") as conn:
        row = repo.get_view(conn, reservation_id)
        if row is None:
            raise ProblemError("not-found", detail="La reserva no existe.")
        ensure_owner_or_admin(user, row["user_id"])
        return _status_models(conn, [row])[0]


def list_reservations(
    *,
    user: User,
    match_id: UUID | None,
    status: str | None,
    user_id: str | None,
    cursor: str | None,
    limit: int,
) -> ReservationPage:
    after_raw = decode_cursor(cursor, ("c", "i"))
    after = (parse_ts(after_raw["c"]), UUID(after_raw["i"])) if after_raw else None
    owner = user_id if user.is_admin else user.sub
    with transaction("api") as conn:
        rows = repo.list_view(
            conn, user_id=owner, match_id=match_id, status=status, after=after, limit=limit
        )
        has_more = len(rows) > limit
        rows = rows[:limit]
        items = _status_models(conn, rows)
    next_cursor = None
    if has_more and rows:
        last = items[-1]
        next_cursor = encode_cursor(
            {"c": last.model_dump(mode="json")["created_at"], "i": str(last.reservation_id)}
        )
    return ReservationPage(items=items, next_cursor=next_cursor)


# --- Vencimiento (US4) ---------------------------------------------------------------------------


def expire_due() -> dict[str, int]:
    """Persiste los vencimientos: reservas EXPIRED y asientos vencidos de vuelta a AVAILABLE.

    La corrección no depende de este paso: la disponibilidad y el estado ya se calculan con now()
    (Principio II). Es idempotente y seguro en paralelo (SKIP LOCKED).
    """
    with transaction("worker") as conn:
        expired = repo.expire_batch(conn, EXPIRY_BATCH)
        released = seats_repo.release_expired_batch(conn, EXPIRY_BATCH * 4)
    if expired:
        emit_metric("ReservationsExpired", len(expired))
        logger.info("Reservas vencidas", extra={"reservations": len(expired), "seats": released})
    return {"reservations": len(expired), "seats": released}
