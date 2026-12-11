"""SQL de las compras (data-model.md, purchases).

Las transiciones son condicionales (WHERE status = 'PENDING', WHERE refund_status = 'PENDING'):
procesar un mensaje duplicado no cambia nada (Principio III). payment_token solo se lee en
read_for_charge y nunca sale en una vista.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from psycopg import errors
from psycopg.rows import DictRow

from app.db import Conn

PROJECTED_STATUS = (
    "CASE WHEN p.status = 'PENDING' AND r.expires_at <= now() THEN 'EXPIRED' ELSE p.status END"
)


def find_open(conn: Conn, reservation_id: UUID) -> UUID | None:
    """Compra no rechazada de la reserva (como mucho una, por el UNIQUE parcial)."""
    row = conn.execute(
        "SELECT id FROM purchases WHERE reservation_id = %s AND status <> 'REJECTED'",
        (reservation_id,),
    ).fetchone()
    return row["id"] if row else None


def insert(
    conn: Conn, *, reservation_id: UUID, user_id: str, amount: Decimal, payment_token: str
) -> tuple[DictRow | None, UUID | None]:
    """Inserta la compra PENDING. Si choca con el UNIQUE parcial, devuelve (None, id existente)."""
    try:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO purchases (reservation_id, user_id, amount, payment_token)
                VALUES (%s, %s, %s, %s)
                RETURNING id, reservation_id, amount, created_at
                """,
                (reservation_id, user_id, amount, payment_token),
            ).fetchone()
        return row, None
    except errors.UniqueViolation:
        return None, find_open(conn, reservation_id)


def mark_attempted(conn: Conn, purchase_id: UUID) -> DictRow | None:
    """Marca el intento de cobro y devuelve lo necesario para cobrar. None si ya no está PENDING."""
    return conn.execute(
        """
        UPDATE purchases SET payment_attempted = true
        WHERE id = %s AND status = 'PENDING'
        RETURNING id, reservation_id, amount, payment_token
        """,
        (purchase_id,),
    ).fetchone()


def get_reservation_id(conn: Conn, purchase_id: UUID) -> UUID | None:
    row = conn.execute(
        "SELECT reservation_id FROM purchases WHERE id = %s", (purchase_id,)
    ).fetchone()
    return row["reservation_id"] if row else None


def lock(conn: Conn, purchase_id: UUID) -> DictRow | None:
    return conn.execute(
        """
        SELECT id, reservation_id, user_id, status, payment_attempted, refund_status
        FROM purchases WHERE id = %s
        FOR UPDATE
        """,
        (purchase_id,),
    ).fetchone()


def finalize(
    conn: Conn,
    purchase_id: UUID,
    *,
    status: str,
    reason: str | None,
    reference: str | None,
    refund_pending: bool = False,
) -> bool:
    cur = conn.execute(
        """
        UPDATE purchases
        SET status = %s, status_reason = %s, payment_reference = coalesce(%s, payment_reference),
            refund_status = CASE WHEN %s THEN 'PENDING' ELSE refund_status END,
            finalized_at = now()
        WHERE id = %s AND status = 'PENDING'
        """,
        (status, reason, reference, refund_pending, purchase_id),
    )
    return cur.rowcount == 1


def refund_status(conn: Conn, purchase_id: UUID) -> str | None:
    row = conn.execute(
        "SELECT refund_status FROM purchases WHERE id = %s", (purchase_id,)
    ).fetchone()
    return str(row["refund_status"]) if row else None


def mark_refunded(conn: Conn, purchase_id: UUID) -> bool:
    cur = conn.execute(
        """
        UPDATE purchases SET refund_status = 'REFUNDED'
        WHERE id = %s AND refund_status = 'PENDING'
        """,
        (purchase_id,),
    )
    return cur.rowcount == 1


def expire_batch(conn: Conn, limit: int) -> list[DictRow]:
    """Vence las compras PENDING cuya reserva venció (FR-017).

    Solo bloquea la compra (SKIP LOCKED); la reserva se lee sin bloquear, porque su expires_at no
    cambia y una reserva vencida ya no se puede confirmar. Así se respeta el orden
    reservas → compras de apply_payment_result sin riesgo de interbloqueo.
    """
    return conn.execute(
        """
        WITH due AS (
            SELECT p.id
            FROM purchases p
            JOIN reservations r ON r.id = p.reservation_id
            WHERE p.status = 'PENDING' AND r.expires_at <= now()
            ORDER BY p.created_at
            LIMIT %s
            FOR UPDATE OF p SKIP LOCKED
        )
        UPDATE purchases p
        SET status = 'EXPIRED', status_reason = 'RESERVATION_EXPIRED', finalized_at = now(),
            refund_status = CASE WHEN p.payment_attempted THEN 'PENDING' ELSE p.refund_status END
        FROM due
        WHERE p.id = due.id AND p.status = 'PENDING'
        RETURNING p.id, p.payment_attempted
        """,
        (limit,),
    ).fetchall()


_VIEW_SELECT = f"""
    SELECT p.id, p.reservation_id, r.match_id, p.user_id, {PROJECTED_STATUS} AS status,
           CASE WHEN p.status = 'PENDING' AND r.expires_at <= now() THEN 'RESERVATION_EXPIRED'
                ELSE p.status_reason END AS status_reason,
           p.refund_status, p.amount, r.expires_at AS reservation_expires_at, p.created_at,
           p.finalized_at, now() AS server_time
    FROM purchases p
    JOIN reservations r ON r.id = p.reservation_id
"""  # noqa: S608 - SQL fijo


def get_view(conn: Conn, purchase_id: UUID) -> DictRow | None:
    return conn.execute(
        _VIEW_SELECT + " WHERE p.id = %s",  # noqa: S608 - SQL fijo
        (purchase_id,),
    ).fetchone()


def of_reservation(conn: Conn, reservation_id: UUID) -> list[DictRow]:
    return conn.execute(
        f"""
        SELECT p.id, {PROJECTED_STATUS} AS status
        FROM purchases p JOIN reservations r ON r.id = p.reservation_id
        WHERE p.reservation_id = %s
        ORDER BY p.created_at, p.id
        """,  # noqa: S608 - SQL fijo
        (reservation_id,),
    ).fetchall()


def list_view(
    conn: Conn,
    *,
    user_id: str | None,
    match_id: UUID | None,
    status: str | None,
    after: tuple[datetime, UUID] | None,
    limit: int,
) -> list[DictRow]:
    """Listado por cursor (created_at DESC, id DESC). Pide limit + 1 filas."""
    clauses: list[str] = []
    params: list[Any] = []
    if user_id is not None:
        clauses.append("p.user_id = %s")
        params.append(user_id)
    if match_id is not None:
        clauses.append("r.match_id = %s")
        params.append(match_id)
    if status is not None:
        clauses.append(f"{PROJECTED_STATUS} = %s")
        params.append(status)
    if after is not None:
        clauses.append("(p.created_at, p.id) < (%s, %s)")
        params.extend(after)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit + 1)
    return conn.execute(
        _VIEW_SELECT + where + " ORDER BY p.created_at DESC, p.id DESC LIMIT %s",  # noqa: S608
        params,
    ).fetchall()


def count_pending_expired(conn: Conn) -> int:
    """Compras PENDING con la reserva vencida (check_invariants)."""
    row = conn.execute(
        """
        SELECT count(*) AS n FROM purchases p JOIN reservations r ON r.id = p.reservation_id
        WHERE p.status = 'PENDING' AND r.expires_at <= now()
        """
    ).fetchone()
    return int(row["n"]) if row else 0
