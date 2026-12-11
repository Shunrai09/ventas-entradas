"""SQL de los asientos (data-model.md, seats; research R9).

La disponibilidad se calcula en el SQL con now(): un asiento HELD cuyo hold_expires_at ya pasó está
disponible aunque el ticker no lo haya liberado (Principio II).
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.rows import DictRow

from app.db import Conn
from app.repositories.errors import LockBusy, translate_errors

_AVAILABLE_SQL = "(status = 'AVAILABLE' OR (status = 'HELD' AND hold_expires_at <= now()))"


def resolve(conn: Conn, match_id: UUID, refs: list[tuple[str, str, int]]) -> list[DictRow]:
    """Busca los asientos pedidos por zona, fila y número, sin bloquear."""
    zones = [r[0] for r in refs]
    rows = [r[1] for r in refs]
    numbers = [r[2] for r in refs]
    return conn.execute(
        """
        SELECT s.id, z.name AS zone, s.row_label, s.seat_number, z.price
        FROM unnest(%s::text[], %s::text[], %s::int[]) AS req (zone, row_label, seat_number)
        JOIN zones z ON z.match_id = %s AND z.name = req.zone
        JOIN seats s ON s.zone_id = z.id AND s.match_id = z.match_id
                    AND s.row_label = req.row_label AND s.seat_number = req.seat_number
        ORDER BY s.id
        """,
        (zones, rows, numbers, match_id),
    ).fetchall()


def lock_nowait(conn: Conn, seat_ids: list[int]) -> tuple[dict[int, bool], list[int]]:
    """Bloquea cada asiento con FOR UPDATE NOWAIT, en orden de id.

    Cada bloqueo va en su propio savepoint: un asiento en disputa no aborta la transacción y se
    puede informar la lista completa. Devuelve la disponibilidad de los bloqueados y los ocupados.
    """
    availability: dict[int, bool] = {}
    busy: list[int] = []
    for seat_id in sorted(seat_ids):
        try:
            with conn.transaction(), translate_errors():
                row = conn.execute(
                    f"SELECT id, {_AVAILABLE_SQL} AS available"  # noqa: S608 - SQL fijo
                    " FROM seats WHERE id = %s FOR UPDATE NOWAIT",
                    (seat_id,),
                ).fetchone()
        except LockBusy:
            busy.append(seat_id)
            continue
        if row is not None:
            availability[seat_id] = bool(row["available"])
    return availability, busy


def hold(conn: Conn, seat_ids: list[int], reservation_id: UUID, expires_at: Any) -> int:
    cur = conn.execute(
        """
        UPDATE seats
        SET status = 'HELD', reservation_id = %s, hold_expires_at = %s
        WHERE id = ANY(%s)
        """,
        (reservation_id, expires_at, seat_ids),
    )
    return cur.rowcount


def mark_sold(conn: Conn, reservation_id: UUID) -> list[int]:
    """Bloquea en orden de id y vende los asientos que esta reserva todavía tiene apartados."""
    conn.execute(
        "SELECT id FROM seats WHERE reservation_id = %s ORDER BY id FOR UPDATE",
        (reservation_id,),
    )
    rows = conn.execute(
        """
        UPDATE seats
        SET status = 'SOLD', hold_expires_at = NULL
        WHERE reservation_id = %s AND status = 'HELD'
        RETURNING id
        """,
        (reservation_id,),
    ).fetchall()
    return [int(r["id"]) for r in rows]


def release_expired_of(conn: Conn, reservation_id: UUID) -> int:
    """Libera los asientos vencidos de una reserva (vencimiento diferido al apartar).

    SKIP LOCKED: un asiento que otra transacción está apartando no se espera; si queda HELD y
    vencido, igual está disponible y el ticker lo persiste.
    """
    cur = conn.execute(
        """
        UPDATE seats
        SET status = 'AVAILABLE', reservation_id = NULL, hold_expires_at = NULL
        WHERE id IN (
            SELECT id FROM seats
            WHERE reservation_id = %s AND status = 'HELD' AND hold_expires_at <= now()
            ORDER BY id
            FOR UPDATE SKIP LOCKED
        )
        """,
        (reservation_id,),
    )
    return cur.rowcount


def release_expired_batch(conn: Conn, limit: int) -> int:
    """Persiste la liberación de los asientos HELD vencidos (ticker, US4).

    Solo toca asientos cuyo apartado venció: uno que otro aficionado volvió a apartar tiene un
    hold_expires_at futuro y no entra.
    """
    cur = conn.execute(
        """
        UPDATE seats
        SET status = 'AVAILABLE', reservation_id = NULL, hold_expires_at = NULL
        WHERE id IN (
            SELECT id FROM seats
            WHERE status = 'HELD' AND hold_expires_at <= now()
            ORDER BY id
            LIMIT %s
            FOR UPDATE SKIP LOCKED
        )
        """,
        (limit,),
    )
    return cur.rowcount


def of_reservations(conn: Conn, reservation_ids: list[UUID]) -> list[DictRow]:
    """Asientos de cada reserva, con el precio al apartar."""
    return conn.execute(
        """
        SELECT rs.reservation_id, z.name AS zone, s.row_label, s.seat_number, rs.price
        FROM reservation_seats rs
        JOIN seats s ON s.id = rs.seat_id
        JOIN zones z ON z.id = s.zone_id
        WHERE rs.reservation_id = ANY(%s)
        ORDER BY rs.reservation_id, s.id
        """,
        (reservation_ids,),
    ).fetchall()
