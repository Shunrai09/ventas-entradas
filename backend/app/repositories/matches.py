"""SQL del catálogo de partidos."""

from __future__ import annotations

from uuid import UUID

from app.db import Conn


def exists(conn: Conn, match_id: UUID) -> bool:
    row = conn.execute("SELECT 1 AS found FROM matches WHERE id = %s", (match_id,)).fetchone()
    return row is not None
