"""Pool de psycopg y transacciones con timeouts (research R17).

- El pool se crea fuera del handler, de forma diferida, y se reutiliza entre invocaciones.
- Cada transacción fija sus timeouts con set_config(..., true), el equivalente de SET LOCAL: no
  cambia la sesión, así que no provoca pinning en RDS Proxy.
- prepare_threshold=None: sin sentencias preparadas del lado del servidor (RDS Proxy).
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Literal, TypeAlias

import psycopg
from psycopg import Connection
from psycopg.conninfo import make_conninfo
from psycopg.rows import DictRow, dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from app.config import get_settings

TxKind = Literal["api", "worker"]
# Conexión de una transacción: los services la reciben y se la pasan a los repositorios, sin
# depender de psycopg (Principio VII).
Conn: TypeAlias = Connection[DictRow]
# Base caída, pool agotado o sentencia cancelada por timeout: 503 con Retry-After (FR-026).
UNAVAILABLE_ERRORS: tuple[type[Exception], ...] = (psycopg.OperationalError, PoolTimeout)

_pool: ConnectionPool[Connection[DictRow]] | None = None
_pool_lock = threading.Lock()


def _secret_conninfo(secret_arn: str) -> dict[str, Any]:
    """Lee las credenciales de Secrets Manager (en AWS, el secreto que administra RDS)."""
    import boto3  # importado aquí: solo hace falta en AWS

    settings = get_settings()
    client = boto3.client("secretsmanager", region_name=settings.aws_region)
    secret = json.loads(client.get_secret_value(SecretId=secret_arn)["SecretString"])
    return {
        "host": settings.db_host or secret["host"],
        "port": secret.get("port", 5432),
        "user": secret["username"],
        "password": secret["password"],
        "dbname": settings.db_name or secret.get("dbname", "ventas"),
    }


def _conninfo() -> str:
    settings = get_settings()
    extra: dict[str, Any] = {"connect_timeout": settings.db_connect_timeout_seconds}
    if settings.db_sslmode:
        extra["sslmode"] = settings.db_sslmode
    if settings.database_url:
        return make_conninfo(settings.database_url, **extra)
    if settings.db_secret_arn:
        return make_conninfo("", **_secret_conninfo(settings.db_secret_arn), **extra)
    raise RuntimeError("Falta DATABASE_URL o DB_SECRET_ARN")


def get_pool() -> ConnectionPool[Connection[DictRow]]:
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                settings = get_settings()
                _pool = ConnectionPool(
                    conninfo=_conninfo(),
                    connection_class=Connection[DictRow],
                    kwargs={
                        "autocommit": True,
                        "row_factory": dict_row,
                        "prepare_threshold": None,
                    },
                    min_size=settings.db_pool_min_size,
                    max_size=settings.db_pool_max_size,
                    timeout=settings.db_pool_timeout_seconds,
                    name="ventas",
                    open=True,
                )
    return _pool


def close_pool() -> None:
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None


@contextmanager
def transaction(kind: TxKind = "api") -> Iterator[Connection[DictRow]]:
    """Una operación de negocio = una transacción, con los timeouts de research R17."""
    settings = get_settings()
    statement_ms = (
        settings.api_statement_timeout_ms if kind == "api" else settings.worker_statement_timeout_ms
    )
    with get_pool().connection() as conn, conn.transaction():
        conn.execute(
            "SELECT set_config('statement_timeout', %s, true),"
            " set_config('lock_timeout', %s, true)",
            (f"{statement_ms}ms", f"{settings.lock_timeout_ms}ms"),
        )
        yield conn
