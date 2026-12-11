"""Compras: confirmar (202), aplicar el resultado del pago y consultar (US2, US3).

Orden de bloqueo: reservations → purchases → seats → tickets (data-model.md).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any
from uuid import UUID

from app.db import Conn, transaction
from app.observability import emit_metric, get_correlation_id, logger, new_correlation_id
from app.problems import ProblemError
from app.repositories import purchases as repo
from app.repositories import reservations as reservations_repo
from app.repositories import seats as seats_repo
from app.repositories import tickets as tickets_repo
from app.schemas.common import decode_cursor, encode_cursor, parse_ts
from app.schemas.purchases import PurchasePage, PurchaseReceipt, PurchaseRequest, PurchaseStatus
from app.schemas.reservations import SeatOut
from app.security import User, ensure_owner_or_admin
from app.services import idempotency, outbox
from app.services.idempotency import StoredResponse
from app.services.reservations import reservation_url

PURCHASE_OPERATION = "POST /v1/reservations/{reservationId}/purchases"
EXPIRY_BATCH = 200


def purchase_url(purchase_id: UUID | str) -> str:
    return f"/v1/purchases/{purchase_id}"


def request_purchase(
    *, user: User, reservation_id: UUID, request: PurchaseRequest, key: str, path: str
) -> StoredResponse:
    """Crea la compra PENDING y el evento purchase.requested en una transacción (R12)."""
    with transaction("api") as conn:
        replay = idempotency.begin(
            conn,
            user_id=user.sub,
            key=key,
            operation=PURCHASE_OPERATION,
            path=path,
            body=request.model_dump(mode="json"),
        )
        if replay is not None:
            return replay
        reservation = reservations_repo.lock(conn, reservation_id)
        if reservation is None:
            raise ProblemError("not-found", detail="La reserva no existe.")
        if reservation["user_id"] != user.sub:
            raise ProblemError("forbidden", detail="La reserva no pertenece al usuario.")
        if reservation["status"] == "CONFIRMED" or reservation["status"] == "CANCELLED":
            raise ProblemError(
                "reservation-not-active",
                detail="La reserva ya no está activa.",
                extensions={"reservation_url": reservation_url(reservation_id)},
            )
        if reservation["status"] == "EXPIRED" or reservation["expired"]:
            raise ProblemError(
                "reservation-expired",
                detail="La reserva venció. Vuelva a la sala y aparte de nuevo.",
                extensions={
                    "expires_at": reservation["expires_at"].isoformat().replace("+00:00", "Z")
                },
            )
        existing = repo.find_open(conn, reservation_id)
        if existing is not None:
            raise _already_exists(existing)
        amount = reservations_repo.amount(conn, reservation_id)
        row, other = repo.insert(
            conn,
            reservation_id=reservation_id,
            user_id=user.sub,
            amount=amount,
            payment_token=request.payment_token,
        )
        if row is None:
            raise _already_exists(other)
        outbox.enqueue(
            conn,
            event_type="purchase.requested",
            aggregate_id=row["id"],
            data={"purchase_id": str(row["id"]), "reservation_id": str(reservation_id)},
            correlation_id=get_correlation_id() or new_correlation_id(),
        )
        receipt = PurchaseReceipt(
            purchase_id=row["id"],
            reservation_id=reservation_id,
            amount=row["amount"],
            created_at=row["created_at"],
        )
        response = idempotency.finish(
            conn,
            user_id=user.sub,
            key=key,
            response=StoredResponse(
                status=202,
                location=purchase_url(row["id"]),
                body=receipt.model_dump(mode="json"),
            ),
        )
    emit_metric("PurchasesRequested")
    logger.info("Compra solicitada", extra={"purchase_id": str(receipt.purchase_id)})
    return response


def _already_exists(purchase_id: UUID | None) -> ProblemError:
    return ProblemError(
        "purchase-already-exists",
        detail="Ya hay una compra en curso o confirmada para esta reserva.",
        extensions={"purchase_url": purchase_url(purchase_id) if purchase_id else None},
    )


def apply_payment_result(
    purchase_id: UUID, *, approved: bool, reference: str | None, reason: str | None
) -> str:
    """Aplica el resultado del cobro. Devuelve el estado final o 'UNCHANGED' si ya no estaba
    PENDING (idempotencia por transición condicional)."""
    with transaction("worker") as conn:
        reservation_id = repo.get_reservation_id(conn, purchase_id)
        if reservation_id is None:
            return "UNCHANGED"
        reservation = reservations_repo.lock(conn, reservation_id)
        purchase = repo.lock(conn, purchase_id)
        if reservation is None or purchase is None or purchase["status"] != "PENDING":
            return "UNCHANGED"
        if not approved:
            repo.finalize(
                conn,
                purchase_id,
                status="REJECTED",
                reason=reason or "PAYMENT_DECLINED",
                reference=None,
            )
            outcome = "REJECTED"
        elif reservation["status"] == "ACTIVE" and not reservation["expired"]:
            outcome = _confirm(conn, purchase_id, reservation, reference)
        else:
            outcome = _expire_with_refund(conn, purchase_id, reference, "APPROVED_AFTER_EXPIRY")
    emit_metric(
        {"CONFIRMED": "PurchasesConfirmed", "REJECTED": "PurchasesRejected"}.get(
            outcome, "PurchasesExpired"
        )
    )
    if outcome == "CONFIRMED":
        emit_metric("ReservationsConfirmed")
    logger.info("Resultado del pago aplicado", extra={"purchase_id": str(purchase_id)})
    return outcome


def _confirm(conn: Conn, purchase_id: UUID, reservation: Any, reference: str | None) -> str:
    reservation_id = reservation["id"]
    expected = reservations_repo.seat_count(conn, reservation_id)
    sold = seats_repo.mark_sold(conn, reservation_id)
    if len(sold) != expected:
        # Algún asiento ya no es de esta reserva (venció y se liberó o se volvió a apartar): la
        # compra no se puede confirmar. Al lanzar, la transacción se revierte y se aplica el
        # camino de vencimiento en una nueva.
        raise _SeatsLost()
    reservations_repo.confirm(conn, reservation_id)
    tickets_repo.insert_for_reservation(
        conn,
        reservation_id=reservation_id,
        purchase_id=purchase_id,
        user_id=reservation["user_id"],
        match_id=reservation["match_id"],
    )
    repo.finalize(conn, purchase_id, status="CONFIRMED", reason=None, reference=reference)
    return "CONFIRMED"


class _SeatsLost(Exception):
    pass


def _expire_with_refund(conn: Conn, purchase_id: UUID, reference: str | None, reason: str) -> str:
    repo.finalize(
        conn,
        purchase_id,
        status="EXPIRED",
        reason="RESERVATION_EXPIRED",
        reference=reference,
        refund_pending=True,
    )
    outbox.enqueue(
        conn,
        event_type="refund.requested",
        aggregate_id=purchase_id,
        data={"purchase_id": str(purchase_id), "reason": reason},
        correlation_id=get_correlation_id() or new_correlation_id(),
    )
    emit_metric("RefundsRequested", dimensions={"reason": reason})
    return "EXPIRED"


def apply_payment_result_safe(
    purchase_id: UUID, *, approved: bool, reference: str | None, reason: str | None
) -> str:
    """apply_payment_result que, si los asientos ya no son de la reserva, vence con reembolso."""
    try:
        return apply_payment_result(
            purchase_id, approved=approved, reference=reference, reason=reason
        )
    except _SeatsLost:
        with transaction("worker") as conn:
            reservation_id = repo.get_reservation_id(conn, purchase_id)
            if reservation_id is not None:
                reservations_repo.lock(conn, reservation_id)
            purchase = repo.lock(conn, purchase_id)
            if purchase is None or purchase["status"] != "PENDING":
                return "UNCHANGED"
            _expire_with_refund(conn, purchase_id, reference, "APPROVED_AFTER_EXPIRY")
        emit_metric("PurchasesExpired")
        return "EXPIRED"


def expire_pending() -> int:
    """Paso del ticker: vence las compras PENDING cuya reserva venció (FR-017).

    Si hubo un intento de cobro, su resultado es incierto: se pide el reembolso UNCERTAIN_CHARGE.
    """
    with transaction("worker") as conn:
        rows = repo.expire_batch(conn, EXPIRY_BATCH)
        for row in rows:
            if row["payment_attempted"]:
                outbox.enqueue(
                    conn,
                    event_type="refund.requested",
                    aggregate_id=row["id"],
                    data={"purchase_id": str(row["id"]), "reason": "UNCERTAIN_CHARGE"},
                    correlation_id=get_correlation_id() or new_correlation_id(),
                )
    if rows:
        emit_metric("PurchasesExpired", len(rows))
        refunds = sum(1 for r in rows if r["payment_attempted"])
        if refunds:
            emit_metric("RefundsRequested", refunds, dimensions={"reason": "UNCERTAIN_CHARGE"})
        logger.info("Compras vencidas", extra={"purchases": len(rows), "refunds": refunds})
    return len(rows)


# --- Consultas (US3) -----------------------------------------------------------------------------


def _status_models(conn: Conn, rows: list[Any]) -> list[PurchaseStatus]:
    reservation_ids = list({r["reservation_id"] for r in rows})
    seats_by: dict[UUID, list[SeatOut]] = defaultdict(list)
    for s in seats_repo.of_reservations(conn, reservation_ids) if reservation_ids else []:
        seats_by[s["reservation_id"]].append(
            SeatOut(zone=s["zone"], row=s["row_label"], number=s["seat_number"], price=s["price"])
        )
    return [
        PurchaseStatus(
            purchase_id=r["id"],
            reservation_id=r["reservation_id"],
            match_id=r["match_id"],
            user_id=r["user_id"],
            status=r["status"],
            status_reason=r["status_reason"],
            refund_status=r["refund_status"],
            seats=seats_by[r["reservation_id"]],
            amount=r["amount"],
            reservation_expires_at=r["reservation_expires_at"],
            created_at=r["created_at"],
            finalized_at=r["finalized_at"],
            server_time=r["server_time"],
        )
        for r in rows
    ]


def get_purchase(*, user: User, purchase_id: UUID) -> PurchaseStatus:
    with transaction("api") as conn:
        row = repo.get_view(conn, purchase_id)
        if row is None:
            raise ProblemError("not-found", detail="La compra no existe.")
        ensure_owner_or_admin(user, row["user_id"])
        return _status_models(conn, [row])[0]


def list_purchases(
    *,
    user: User,
    match_id: UUID | None,
    status: str | None,
    user_id: str | None,
    cursor: str | None,
    limit: int,
) -> PurchasePage:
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
    if has_more and items:
        last = items[-1]
        next_cursor = encode_cursor(
            {"c": last.model_dump(mode="json")["created_at"], "i": str(last.purchase_id)}
        )
    return PurchasePage(items=items, next_cursor=next_cursor)
