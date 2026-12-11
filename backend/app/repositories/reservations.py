"""SQL de las reservas (data-model.md, reservations y reservation_seats).

El estado expuesto se proyecta en el SQL: una reserva ACTIVE con expires_at <= now() se devuelve
EXPIRED aunque el ticker no la haya persistido (FR-019).
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from psycopg.rows import DictRow

from app.db import Conn
from app.repositories.errors import translate_errors

PROJECTED_STATUS = (
    "CASE WHEN r.status = 'ACTIVE' AND r.expires_at <= now() THEN 'EXPIRED' ELSE r.status END"
)


def insert(conn: Conn, *, match_id: UUID, user_id: str, ttl_seconds: int) -> DictRow:
    """expires_at = now() + ttl en el mismo INSERT: exactamente 300 s después de created_at."""
    with translate_errors():
        row = conn.execute(
            """
            INSERT INTO reservations (match_id, user_id, status, expires_at)
            VALUES (%s, %s, 'ACTIVE', now() + make_interval(secs => %s))
            RETURNING id, match_id, user_id, created_at, expires_at
            """,
            (match_id, user_id, ttl_seconds),
        ).fetchone()
    if row is None:
        raise RuntimeError("La consulta no devolvió filas")
    return row


def insert_seats(conn: Conn, reservation_id: UUID, seats: list[tuple[int, Decimal]]) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO reservation_seats (reservation_id, seat_id, price) VALUES (%s, %s, %s)",
            [(reservation_id, seat_id, price) for seat_id, price in seats],
        )


def find_active_for_update(conn: Conn, user_id: str, match_id: UUID) -> DictRow | None:
    """Reserva ACTIVE (persistida) del aficionado en el partido, bloqueada."""
    return conn.execute(
        """
        SELECT id, expires_at, expires_at <= now() AS expired
        FROM reservations
        WHERE user_id = %s AND match_id = %s AND status = 'ACTIVE'
        FOR UPDATE
        """,
        (user_id, match_id),
    ).fetchone()


def find_live(conn: Conn, user_id: str, match_id: UUID) -> UUID | None:
    """Reserva activa y no vencida del aficionado, sin bloquear (para informar en un 403)."""
    row = conn.execute(
        """
        SELECT id FROM reservations
        WHERE user_id = %s AND match_id = %s AND status = 'ACTIVE' AND expires_at > now()
        """,
        (user_id, match_id),
    ).fetchone()
    return row["id"] if row else None


def expire(conn: Conn, reservation_id: UUID) -> bool:
    cur = conn.execute(
        """
        UPDATE reservations SET status = 'EXPIRED', expired_at = now()
        WHERE id = %s AND status = 'ACTIVE' AND expires_at <= now()
        """,
        (reservation_id,),
    )
    return cur.rowcount == 1


def expire_batch(conn: Conn, limit: int) -> list[UUID]:
    """Persiste el vencimiento de reservas ACTIVE vencidas, en lotes y con SKIP LOCKED."""
    rows = conn.execute(
        """
        WITH due AS (
            SELECT id FROM reservations
            WHERE status = 'ACTIVE' AND expires_at <= now()
            ORDER BY expires_at
            LIMIT %s
            FOR UPDATE SKIP LOCKED
        )
        UPDATE reservations r
        SET status = 'EXPIRED', expired_at = now()
        FROM due
        WHERE r.id = due.id
        RETURNING r.id
        """,
        (limit,),
    ).fetchall()
    return [r["id"] for r in rows]


def lock(conn: Conn, reservation_id: UUID) -> DictRow | None:
    return conn.execute(
        """
        SELECT id, match_id, user_id, status, expires_at, expires_at <= now() AS expired
        FROM reservations
        WHERE id = %s
        FOR UPDATE
        """,
        (reservation_id,),
    ).fetchone()


def confirm(conn: Conn, reservation_id: UUID) -> bool:
    cur = conn.execute(
        """
        UPDATE reservations SET status = 'CONFIRMED', confirmed_at = now()
        WHERE id = %s AND status = 'ACTIVE'
        """,
        (reservation_id,),
    )
    return cur.rowcount == 1


def seat_count(conn: Conn, reservation_id: UUID) -> int:
    row = conn.execute(
        "SELECT count(*) AS n FROM reservation_seats WHERE reservation_id = %s",
        (reservation_id,),
    ).fetchone()
    return int(row["n"]) if row else 0


def amount(conn: Conn, reservation_id: UUID) -> Decimal:
    row = conn.execute(
        "SELECT coalesce(sum(price), 0) AS amount FROM reservation_seats WHERE reservation_id = %s",
        (reservation_id,),
    ).fetchone()
    return Decimal(row["amount"]) if row else Decimal(0)


_VIEW_SELECT = f"""
    SELECT r.id, r.match_id, r.user_id, {PROJECTED_STATUS} AS status, r.created_at, r.expires_at,
           (SELECT coalesce(sum(rs.price), 0) FROM reservation_seats rs
            WHERE rs.reservation_id = r.id) AS amount,
           now() AS server_time
    FROM reservations r
"""  # noqa: S608 - SQL fijo


def get_view(conn: Conn, reservation_id: UUID) -> DictRow | None:
    return conn.execute(
        _VIEW_SELECT + " WHERE r.id = %s",  # noqa: S608 - SQL fijo
        (reservation_id,),
    ).fetchone()


def list_view(
    conn: Conn,
    *,
    user_id: str | None,
    match_id: UUID | None,
    status: str | None,
    after: tuple[datetime, UUID] | None,
    limit: int,
) -> list[DictRow]:
    """Listado por cursor, ordenado por created_at DESC, id DESC. Pide limit + 1 filas."""
    clauses: list[str] = []
    params: list[Any] = []
    if user_id is not None:
        clauses.append("r.user_id = %s")
        params.append(user_id)
    if match_id is not None:
        clauses.append("r.match_id = %s")
        params.append(match_id)
    if status is not None:
        clauses.append(f"{PROJECTED_STATUS} = %s")
        params.append(status)
    if after is not None:
        clauses.append("(r.created_at, r.id) < (%s, %s)")
        params.extend(after)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit + 1)
    return conn.execute(
        _VIEW_SELECT + where + " ORDER BY r.created_at DESC, r.id DESC LIMIT %s",  # noqa: S608
        params,
    ).fetchall()
