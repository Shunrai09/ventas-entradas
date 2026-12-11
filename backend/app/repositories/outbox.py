"""SQL del outbox (data-model.md, outbox; research R13)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from app.db import Conn


def insert(
    conn: Conn,
    *,
    event_type: str,
    aggregate_id: UUID,
    payload: dict[str, Any],
    correlation_id: str,
) -> None:
    conn.execute(
        """
        INSERT INTO outbox (event_type, aggregate_id, payload, correlation_id)
        VALUES (%s, %s, %s, %s)
        """,
        (event_type, aggregate_id, Jsonb(payload), correlation_id),
    )


def claim(conn: Conn, *, limit: int, claim_seconds: int) -> list[DictRow]:
    """Reclama hasta `limit` eventos pendientes y fija claimed_until (FOR UPDATE SKIP LOCKED)."""
    return conn.execute(
        """
        WITH pending AS (
            SELECT id
            FROM outbox
            WHERE sent_at IS NULL
              AND (claimed_until IS NULL OR claimed_until <= now())
            ORDER BY id
            LIMIT %s
            FOR UPDATE SKIP LOCKED
        )
        UPDATE outbox o
        SET claimed_until = now() + make_interval(secs => %s)
        FROM pending
        WHERE o.id = pending.id
        RETURNING o.id, o.event_id, o.event_type, o.aggregate_id, o.payload, o.correlation_id,
                  o.created_at
        """,
        (limit, claim_seconds),
    ).fetchall()


def mark_sent(conn: Conn, ids: list[int]) -> int:
    if not ids:
        return 0
    cur = conn.execute(
        "UPDATE outbox SET sent_at = now() WHERE id = ANY(%s) AND sent_at IS NULL", (ids,)
    )
    return cur.rowcount


def backlog(conn: Conn) -> DictRow:
    """Pendientes y antigüedad del más viejo, en segundos."""
    row = conn.execute(
        """
        SELECT count(*) AS pending,
               coalesce(extract(epoch FROM now() - min(created_at)), 0) AS oldest_age_seconds
        FROM outbox
        WHERE sent_at IS NULL
        """
    ).fetchone()
    if row is None:
        raise RuntimeError("La consulta no devolvió filas")
    return row
