"""SQL de las salas de espera (data-model.md, waiting_rooms)."""

from __future__ import annotations

from uuid import UUID

from psycopg.rows import DictRow

from app.db import Conn


def create(conn: Conn, match_id: UUID, capacity: int, access_ttl_seconds: int) -> None:
    conn.execute(
        """
        INSERT INTO waiting_rooms (match_id, capacity, access_ttl_seconds)
        VALUES (%s, %s, %s)
        ON CONFLICT (match_id) DO NOTHING
        """,
        (match_id, capacity, access_ttl_seconds),
    )


def get(conn: Conn, match_id: UUID) -> DictRow | None:
    return conn.execute(
        """
        SELECT match_id, capacity, access_ttl_seconds, admitted_watermark
        FROM waiting_rooms WHERE match_id = %s
        """,
        (match_id,),
    ).fetchone()


def lock(conn: Conn, match_id: UUID) -> DictRow | None:
    """Serializa los ciclos de admisión de la sala (research R4).

    FOR NO KEY UPDATE y no FOR UPDATE: el ciclo solo cambia admitted_watermark, y así no choca
    con el FOR KEY SHARE que toma la FK de cada INSERT en turns. Los ingresos no esperan al ciclo.
    """
    return conn.execute(
        """
        SELECT match_id, capacity, access_ttl_seconds, admitted_watermark
        FROM waiting_rooms WHERE match_id = %s
        FOR NO KEY UPDATE
        """,
        (match_id,),
    ).fetchone()


def advance_watermark(conn: Conn, match_id: UUID, watermark: int) -> None:
    conn.execute(
        """
        UPDATE waiting_rooms
        SET admitted_watermark = GREATEST(admitted_watermark, %s), updated_at = now()
        WHERE match_id = %s
        """,
        (watermark, match_id),
    )


def all_match_ids(conn: Conn) -> list[UUID]:
    return [r["match_id"] for r in conn.execute("SELECT match_id FROM waiting_rooms").fetchall()]
