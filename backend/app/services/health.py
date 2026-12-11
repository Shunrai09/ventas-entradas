"""Comprobación de salud: una consulta trivial por el pool."""

from __future__ import annotations

from app.db import transaction
from app.repositories import health as repo


def check() -> None:
    with transaction("api") as conn:
        repo.ping(conn)
