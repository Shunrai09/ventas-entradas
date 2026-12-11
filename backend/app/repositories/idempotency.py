"""SQL de las claves de idempotencia (data-model.md, idempotency_keys)."""

from __future__ import annotations

from typing import Any

from psycopg.rows import DictRow
from psycopg.types.json import Jsonb

from app.db import Conn
from app.repositories.errors import translate_errors

PROVISIONAL_STATUS = 0


def insert_provisional(
    conn: Conn, user_id: str, key: str, operation: str, fingerprint: str
) -> bool:
    """Inserta la clave con una respuesta provisional. False si ya existe.

    Si otra transacción insertó la misma clave y no terminó, el INSERT espera en el índice de la
    PK hasta que termine, con lock_timeout como tope (LockNotAvailable).
    """
    with translate_errors():
        row = conn.execute(
            """
        INSERT INTO idempotency_keys
            (user_id, key, operation, request_fingerprint, response_status, response_body)
        VALUES (%s, %s, %s, %s, %s, '{}'::jsonb)
        ON CONFLICT (user_id, key) DO NOTHING
        RETURNING 1 AS inserted
        """,
            (user_id, key, operation, fingerprint, PROVISIONAL_STATUS),
        ).fetchone()
    return row is not None


def get(conn: Conn, user_id: str, key: str) -> DictRow | None:
    return conn.execute(
        """
        SELECT request_fingerprint, response_status, response_location, response_body,
               expires_at <= now() AS expired
        FROM idempotency_keys
        WHERE user_id = %s AND key = %s
        """,
        (user_id, key),
    ).fetchone()


def delete(conn: Conn, user_id: str, key: str) -> None:
    conn.execute("DELETE FROM idempotency_keys WHERE user_id = %s AND key = %s", (user_id, key))


def complete(
    conn: Conn,
    user_id: str,
    key: str,
    status: int,
    location: str | None,
    body: dict[str, Any],
) -> None:
    conn.execute(
        """
        UPDATE idempotency_keys
        SET response_status = %s, response_location = %s, response_body = %s
        WHERE user_id = %s AND key = %s
        """,
        (status, location, Jsonb(body), user_id, key),
    )


def delete_expired(conn: Conn, limit: int = 5000) -> int:
    cur = conn.execute(
        """
        DELETE FROM idempotency_keys
        WHERE ctid IN (
            SELECT ctid FROM idempotency_keys WHERE expires_at <= now() LIMIT %s
        )
        """,
        (limit,),
    )
    return cur.rowcount
