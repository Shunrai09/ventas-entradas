"""SQL de las entradas (data-model.md, tickets)."""

from __future__ import annotations

from uuid import UUID

from app.db import Conn


def count_for(conn: Conn, user_id: str, match_id: UUID) -> int:
    row = conn.execute(
        "SELECT count(*) AS n FROM tickets WHERE user_id = %s AND match_id = %s",
        (user_id, match_id),
    ).fetchone()
    return int(row["n"]) if row else 0


def insert_for_reservation(
    conn: Conn, *, reservation_id: UUID, purchase_id: UUID, user_id: str, match_id: UUID
) -> int:
    """Una entrada por asiento de la reserva. UNIQUE (match_id, seat_id) es la última garantía."""
    cur = conn.execute(
        """
        INSERT INTO tickets (match_id, seat_id, user_id, purchase_id)
        SELECT %s, rs.seat_id, %s, %s
        FROM reservation_seats rs
        WHERE rs.reservation_id = %s
        ORDER BY rs.seat_id
        """,
        (match_id, user_id, purchase_id, reservation_id),
    )
    return cur.rowcount
