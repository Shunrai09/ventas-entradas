"""Infraestructura de pruebas (T036).

- Base ventas_test en el PostgreSQL de compose, creada y migrada al iniciar la sesión (aplica las
  secciones migrate:up en orden). Sin mocks de la base.
- TRUNCATE ... RESTART IDENTITY CASCADE entre pruebas.
- Par de claves RSA de prueba inyectado en Settings.
- Colas payments-test purgadas entre pruebas.
- Servidor uvicorn real en un hilo, con un pool de 50 conexiones, y un cliente httpx contra él.
"""

from __future__ import annotations

import os
import re
import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from tests.support import auth

# --- Configuración antes de importar la aplicación ------------------------------------------------

_BASE_URL = os.environ.get("DATABASE_URL", "postgresql://ventas:ventas_dev@localhost:5433/ventas")
_params = conninfo_to_dict(_BASE_URL)
ADMIN_URL = make_conninfo(_BASE_URL, dbname="postgres")
TEST_DB = "ventas_test"
TEST_URL = make_conninfo(_BASE_URL, dbname=TEST_DB)

os.environ.update(
    {
        "DATABASE_URL": TEST_URL,
        "DB_POOL_MIN_SIZE": "1",
        "DB_POOL_MAX_SIZE": "50",
        "JWT_PUBLIC_KEY": auth.PUBLIC_KEY,
        "JWT_PUBLIC_KEY_FILE": "",
        "JWT_JWKS_URL": "",
        "JWT_ISSUER": auth.ISSUER,
        "JWT_AUDIENCE": auth.AUDIENCE,
        "GATEWAY_SLOW_DELAY_SECONDS": "0.2",
        "METRICS_ENABLED": "false",
        "POWERTOOLS_TRACE_DISABLED": "true",
        "POWERTOOLS_LOG_LEVEL": os.environ.get("TEST_LOG_LEVEL", "WARNING"),
        "SQS_ENDPOINT_URL": os.environ.get("SQS_ENDPOINT_URL", "http://localhost:9324"),
        "PAYMENTS_QUEUE_URL": os.environ.get(
            "PAYMENTS_QUEUE_URL", "http://localhost:9324/000000000000/payments-test"
        ),
        "AWS_ACCESS_KEY_ID": os.environ.get("AWS_ACCESS_KEY_ID", "local"),
        "AWS_SECRET_ACCESS_KEY": os.environ.get("AWS_SECRET_ACCESS_KEY", "local"),
        "AWS_REGION": os.environ.get("AWS_REGION", "us-east-1"),
        "AWS_DEFAULT_REGION": os.environ.get("AWS_DEFAULT_REGION", "us-east-1"),
    }
)

import httpx  # noqa: E402
import pytest  # noqa: E402
import uvicorn  # noqa: E402

from app import db as app_db  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.integrations import payment_gateway, sqs  # noqa: E402
from app.main import app  # noqa: E402
from app.security import reset_key_cache  # noqa: E402
from app.services import retry  # noqa: E402
from tests.support.factories import connect  # noqa: E402

MIGRATIONS = Path(__file__).resolve().parents[1] / "migrations"
TABLES = (
    "turns, waiting_rooms, tickets, purchases, reservation_seats, seats, reservations, zones, "
    "matches, idempotency_keys, outbox"
)


def _migrate_up_sections() -> list[str]:
    sections = []
    for path in sorted(MIGRATIONS.glob("*.sql")):
        text = path.read_text(encoding="utf-8")
        match = re.search(r"--\s*migrate:up(.*?)(--\s*migrate:down|\Z)", text, re.S)
        if match:
            sections.append(match.group(1))
    return sections


def _create_test_database() -> None:
    with psycopg.connect(ADMIN_URL, autocommit=True) as admin:
        admin.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {TEST_DB}")
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("ALTER DATABASE ventas_test SET idle_in_transaction_session_timeout = '5s'")
        for sql in _migrate_up_sections():
            conn.execute(sql.encode())  # sin parámetros: admite varias sentencias


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="session", autouse=True)
def _database() -> Iterator[None]:
    get_settings.cache_clear()
    reset_key_cache()
    sqs.reset_client()
    _create_test_database()
    yield
    app_db.close_pool()


@pytest.fixture(scope="session")
def server(_database: None) -> Iterator[str]:
    """Servidor uvicorn real en un hilo, con la app y las rutas solo de prueba."""

    def boom() -> None:
        raise RuntimeError("error forzado con datos internos: no debe filtrarse")

    if not any(getattr(r, "path", "") == "/v1/_test/boom" for r in app.routes):
        app.add_api_route("/v1/_test/boom", boom, methods=["GET"], include_in_schema=False)
    port = _free_port()
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", lifespan="off", backlog=4096
    )
    srv = uvicorn.Server(config)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not srv.started and time.monotonic() < deadline:
        time.sleep(0.05)
    if not srv.started:
        raise RuntimeError("uvicorn no arrancó")
    yield f"http://127.0.0.1:{port}"
    srv.should_exit = True
    thread.join(10)


@pytest.fixture()
def client(server: str) -> Iterator[httpx.Client]:
    with httpx.Client(base_url=server, timeout=30) as c:
        yield c


@pytest.fixture()
def db(_database: None) -> Iterator[psycopg.Connection[Any]]:
    with connect(TEST_URL) as conn:
        yield conn


@pytest.fixture(autouse=True)
def _clean_state(_database: None) -> Iterator[None]:
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")  # noqa: S608
    payment_gateway.reset()
    _purge_queues()
    yield


def _purge_queues() -> None:
    url = get_settings().payments_queue_url
    try:
        client = sqs.get_client()
        for queue in (url, url + "-dlq"):
            client.purge_queue(QueueUrl=queue)
    except Exception:  # noqa: BLE001 - las pruebas sin SQS no lo necesitan
        pass


@pytest.fixture(autouse=True)
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Registra las esperas de los reintentos en lugar de dormir (1, 2 y 4 s)."""
    recorded: list[float] = []
    monkeypatch.setattr(retry, "_default_sleep", recorded.append)
    return recorded


@pytest.fixture()
def base_url(server: str) -> str:
    return server
