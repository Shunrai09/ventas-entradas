"""SQL de los turnos de la sala (data-model.md, turns; research R3 a R7).

La sala lee reservations para proyectar el estado, pero nunca la bloquea ni la modifica
(Principio IX). Las banderas que dependen del tiempo se calculan con now() en el SQL.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import errors
from psycopg.rows import DictRow

from app.db import Conn

# Motivo por el que terminó la ocupación de un turno admitido, o NULL si sigue ocupando.
_END_REASON = """
    CASE
        WHEN r.status = 'CONFIRMED' THEN 'PURCHASED'
        WHEN r.id IS NOT NULL AND (r.status <> 'ACTIVE' OR r.expires_at <= now())
            THEN 'RESERVATION_EXPIRED'
        WHEN r.id IS NULL AND t.access_expires_at <= now() THEN 'ACCESS_EXPIRED'
    END
"""

_TURN_SELECT = f"""
    SELECT t.id, t.match_id, t.user_id, t.queue_number, t.state, t.joined_at, t.admitted_at,
           t.access_expires_at, t.reservation_id, t.ended_reason,
           CASE WHEN t.state = 'ADMITTED' THEN {_END_REASON} END AS pending_end_reason,
           (t.access_expires_at > now()) AS access_valid,
           w.admitted_watermark, now() AS server_time
    FROM turns t
    JOIN waiting_rooms w ON w.match_id = t.match_id
    LEFT JOIN reservations r ON r.id = t.reservation_id
"""  # noqa: S608 - SQL fijo

# Estado proyectado en SQL (para filtrar y contar); services/waiting_room.py proyecta lo mismo en
# Python a partir de pending_end_reason.
_PROJECTED_STATE = f"""
    CASE WHEN t.state = 'ADMITTED' AND ({_END_REASON}) IS NOT NULL THEN 'ENDED' ELSE t.state END
"""  # noqa: S608 - SQL fijo


def find_current(conn: Conn, match_id: UUID, user_id: str) -> DictRow | None:
    return conn.execute(
        _TURN_SELECT  # noqa: S608 - SQL fijo
        + " WHERE t.match_id = %s AND t.user_id = %s AND t.state IN ('WAITING', 'ADMITTED')",
        (match_id, user_id),
    ).fetchone()


def lock_current(conn: Conn, match_id: UUID, user_id: str) -> DictRow | None:
    """Bloquea el turno vigente del aficionado (solo la fila de turns) para apartar (R5)."""
    return conn.execute(
        _TURN_SELECT  # noqa: S608 - SQL fijo
        + " WHERE t.match_id = %s AND t.user_id = %s AND t.state IN ('WAITING', 'ADMITTED')"
        + " FOR UPDATE OF t",
        (match_id, user_id),
    ).fetchone()


def get(conn: Conn, turn_id: UUID) -> DictRow | None:
    return conn.execute(
        _TURN_SELECT + " WHERE t.id = %s",  # noqa: S608 - SQL fijo
        (turn_id,),
    ).fetchone()


def insert(conn: Conn, match_id: UUID, user_id: str) -> DictRow | None:
    """Inserta un turno WAITING. None si el UNIQUE parcial detecta un turno vigente concurrente."""
    try:
        with conn.transaction():
            row = conn.execute(
                """
                INSERT INTO turns (match_id, user_id) VALUES (%s, %s)
                RETURNING id, match_id, queue_number, joined_at
                """,
                (match_id, user_id),
            ).fetchone()
        return row
    except errors.UniqueViolation:
        return None


def end_finished(conn: Conn, match_id: UUID, user_id: str | None = None) -> list[DictRow]:
    """Termina los turnos admitidos cuya ocupación acabó (R4 paso 1 y fin diferido de R6).

    El UPDATE vuelve a comprobar reservation_id: si una reserva se vinculó mientras tanto, el turno
    no se termina con un motivo viejo.
    """
    params: list[Any] = [match_id]
    user_filter = ""
    if user_id is not None:
        user_filter = " AND t.user_id = %s"
        params.append(user_id)
    return conn.execute(
        f"""
        WITH finished AS (
            SELECT t.id, t.reservation_id, {_END_REASON} AS reason
            FROM turns t
            LEFT JOIN reservations r ON r.id = t.reservation_id
            WHERE t.match_id = %s AND t.state = 'ADMITTED'{user_filter}
        )
        UPDATE turns t
        SET state = 'ENDED', ended_at = now(), ended_reason = f.reason
        FROM finished f
        WHERE t.id = f.id AND f.reason IS NOT NULL AND t.state = 'ADMITTED'
          AND t.reservation_id IS NOT DISTINCT FROM f.reservation_id
        RETURNING t.id, t.ended_reason
        """,  # noqa: S608 - SQL fijo; solo se agrega un filtro parametrizado
        params,
    ).fetchall()


def count_admitted(conn: Conn, match_id: UUID) -> int:
    row = conn.execute(
        "SELECT count(*) AS n FROM turns WHERE match_id = %s AND state = 'ADMITTED'", (match_id,)
    ).fetchone()
    return int(row["n"]) if row else 0


def count_waiting(conn: Conn, match_id: UUID) -> int:
    row = conn.execute(
        "SELECT count(*) AS n FROM turns WHERE match_id = %s AND state = 'WAITING'", (match_id,)
    ).fetchone()
    return int(row["n"]) if row else 0


def admit_next(conn: Conn, match_id: UUID, count: int, ttl_seconds: int) -> list[DictRow]:
    """Admite a los primeros en espera por queue_number (sin SKIP LOCKED: orden de llegada)."""
    return conn.execute(
        """
        WITH next AS (
            SELECT id FROM turns
            WHERE match_id = %s AND state = 'WAITING'
            ORDER BY queue_number
            LIMIT %s
            FOR UPDATE
        )
        UPDATE turns t
        SET state = 'ADMITTED', admitted_at = now(),
            access_expires_at = now() + make_interval(secs => %s)
        FROM next
        WHERE t.id = next.id
        RETURNING t.queue_number, extract(epoch FROM now() - t.joined_at) AS wait_seconds
        """,
        (match_id, count, ttl_seconds),
    ).fetchall()


def link_reservation(conn: Conn, turn_id: UUID, reservation_id: UUID) -> None:
    conn.execute(
        "UPDATE turns SET reservation_id = %s WHERE id = %s AND state = 'ADMITTED'",
        (reservation_id, turn_id),
    )


def summary(conn: Conn, match_id: UUID) -> DictRow:
    row = conn.execute(
        f"""
        SELECT count(*) FILTER (WHERE t.state = 'WAITING') AS waiting_count,
               count(*) FILTER (WHERE {_PROJECTED_STATE} = 'ADMITTED') AS admitted_count
        FROM turns t
        LEFT JOIN reservations r ON r.id = t.reservation_id
        WHERE t.match_id = %s AND t.state IN ('WAITING', 'ADMITTED')
        """,  # noqa: S608 - SQL fijo
        (match_id,),
    ).fetchone()
    if row is None:
        raise RuntimeError("La consulta no devolvió filas")
    return row


def count_live_access(conn: Conn, match_id: UUID) -> int:
    """Accesos vigentes proyectados (check_invariants y pruebas de capacidad)."""
    row = conn.execute(
        f"""
        SELECT count(*) AS n
        FROM turns t LEFT JOIN reservations r ON r.id = t.reservation_id
        WHERE t.match_id = %s AND t.state = 'ADMITTED' AND {_PROJECTED_STATE} = 'ADMITTED'
        """,  # noqa: S608 - SQL fijo
        (match_id,),
    ).fetchone()
    return int(row["n"]) if row else 0


def list_admin(
    conn: Conn, match_id: UUID, *, state: str | None, after_queue: int | None, limit: int
) -> list[DictRow]:
    """Turnos por queue_number ascendente, con el estado proyectado. Pide limit + 1 filas."""
    clauses = ["t.match_id = %s"]
    params: list[Any] = [match_id]
    if state is not None:
        clauses.append(f"({_PROJECTED_STATE}) = %s")
        params.append(state)
    if after_queue is not None:
        clauses.append("t.queue_number > %s")
        params.append(after_queue)
    params.append(limit + 1)
    return conn.execute(
        _TURN_SELECT  # noqa: S608 - SQL fijo; filtros parametrizados
        + " WHERE "
        + " AND ".join(clauses)
        + " ORDER BY t.queue_number LIMIT %s",
        params,
    ).fetchall()
