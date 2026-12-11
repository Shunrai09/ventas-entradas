"""Comprobación de la conexión a PostgreSQL."""

from __future__ import annotations

from app.db import Conn


def ping(conn: Conn) -> None:
    conn.execute("SELECT 1")
