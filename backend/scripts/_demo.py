"""Utilidades comunes de las demos y de la carga: tokens de desarrollo y HTTP con urllib.

Las demos corren donde haya acceso a la API y a las claves de .dev-keys/, por ejemplo:
    docker compose exec api python scripts/demo_flow.py
"""

from __future__ import annotations

import functools
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cryptography.hazmat.primitives import serialization  # noqa: E402
from issue_token import DEFAULT_KEYS_DIR, ensure_key_pair, issue_token  # noqa: E402

API_URL = os.environ.get("API_URL", "http://localhost:8000").rstrip("/")
SEED_MATCH_ID = "11111111-1111-4111-8111-111111111111"
_KEYS_DIR = Path(os.environ.get("DEV_KEYS_DIR", "/run/dev-keys"))
if not (_KEYS_DIR / "jwt_private.pem").exists():
    _KEYS_DIR = DEFAULT_KEYS_DIR


@functools.cache
def _private_key() -> Any:
    """Carga la clave una sola vez: cargar un PEM RSA valida la clave y cuesta decenas de ms."""
    return serialization.load_pem_private_key(ensure_key_pair(_KEYS_DIR), password=None)


def token(sub: str, role: str = "fan") -> str:
    return issue_token(
        _private_key(),
        sub=sub,
        roles=["fan", "admin"] if role == "both" else [role],
        issuer=os.environ.get("JWT_ISSUER", "ventas-entradas-local"),
        audience=os.environ.get("JWT_AUDIENCE", "ventas-entradas-api"),
        ttl_seconds=3600,
    )


@dataclass
class Reply:
    status: int
    headers: dict[str, str]
    body: Any

    def show(self, label: str) -> Reply:
        print(f"\n== {label}: HTTP {self.status}")
        for h in ("Location", "Retry-After"):
            if h in self.headers:
                print(f"   {h}: {self.headers[h]}")
        print("   " + json.dumps(self.body, ensure_ascii=False)[:600])
        return self


def call(
    method: str,
    path: str,
    tok: str | None = None,
    body: Any = None,
    key: str | None = None,
    timeout: float = 30.0,
) -> Reply:
    headers = {"Content-Type": "application/json"}
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    if method == "POST":
        headers["Idempotency-Key"] = key or str(uuid.uuid4())
    data = json.dumps(body if body is not None else {}).encode() if method == "POST" else None
    req = urllib.request.Request(API_URL + path, data=data, headers=headers, method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - URL de la API local
            raw = resp.read()
            headers = {k.title(): v for k, v in resp.headers.items()}
            return Reply(resp.status, headers, json.loads(raw) if raw else None)
    except urllib.error.HTTPError as err:
        raw = err.read()
        headers = {k.title(): v for k, v in err.headers.items()}
        return Reply(err.code, headers, json.loads(raw) if raw else None)


def database_url() -> str:
    return os.environ.get("DATABASE_URL", "postgresql://ventas:ventas_dev@localhost:5433/ventas")


def create_demo_match(capacity: int, rows: int = 4, per_row: int = 20) -> str:
    """Partido propio de la demo, con una zona y su sala, para no tocar el partido del seed."""
    import psycopg

    match_id = str(uuid.uuid4())
    with psycopg.connect(database_url(), autocommit=True) as conn:
        conn.execute(
            "INSERT INTO matches (id, name, venue, starts_at)"
            " VALUES (%s, 'Partido de demostración', 'Estadio Demo', now() + interval '1 day')",
            (match_id,),
        )
        zone_id = conn.execute(
            "INSERT INTO zones (match_id, name, price) VALUES (%s, 'Tribuna', 250) RETURNING id",
            (match_id,),
        ).fetchone()
        if zone_id is None:
            raise RuntimeError("No se pudo crear la zona de la demo")
        conn.execute(
            "INSERT INTO seats (match_id, zone_id, row_label, seat_number)"
            " SELECT %s, %s, chr(64 + r), n FROM generate_series(1, %s) r,"
            " generate_series(1, %s) n ORDER BY r, n",
            (match_id, zone_id[0], rows, per_row),
        )
        conn.execute(
            "INSERT INTO waiting_rooms (match_id, capacity, access_ttl_seconds)"
            " VALUES (%s, %s, 120)",
            (match_id, capacity),
        )
    return match_id
