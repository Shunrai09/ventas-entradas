"""Errores de los repositorios, sin tipos de psycopg (Principio VII).

Los services reaccionan a estos errores (por ejemplo, 409 ante un bloqueo ocupado) sin importar
psycopg. Después de cualquiera de ellos la transacción queda abortada: el service solo puede
lanzar su Problem Details y dejar que se revierta.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from psycopg import errors


class RepositoryError(Exception):
    """Base de los errores de los repositorios."""


class LockBusy(RepositoryError):
    """Fila bloqueada por otra transacción: NOWAIT o lock_timeout agotado (SQLSTATE 55P03)."""


class UniqueConflict(RepositoryError):
    """Violación de un índice UNIQUE (SQLSTATE 23505)."""

    def __init__(self, constraint: str | None) -> None:
        super().__init__(constraint or "")
        self.constraint = constraint


@contextmanager
def translate_errors() -> Iterator[None]:
    try:
        yield
    except errors.LockNotAvailable as exc:
        raise LockBusy() from exc
    except errors.UniqueViolation as exc:
        raise UniqueConflict(exc.diag.constraint_name) from exc
