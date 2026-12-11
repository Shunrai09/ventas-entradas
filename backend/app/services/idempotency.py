"""Idempotencia transaccional de los POST (Principio III, data-model.md).

La clave se inserta al inicio de la transacción de negocio y su respuesta se completa antes del
commit. Un rechazo de negocio revierte todo, incluida la clave: solo se guardan los éxitos.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from app.db import Conn
from app.problems import ProblemError
from app.repositories import idempotency as repo
from app.repositories.errors import LockBusy

MIN_KEY_LENGTH = 8
MAX_KEY_LENGTH = 128


@dataclass
class StoredResponse:
    """Recibo inmutable de un POST: código, Location y cuerpo (research R10)."""

    status: int
    location: str | None
    body: dict[str, Any]
    replayed: bool = False
    headers: dict[str, str] = field(default_factory=dict)


def validate_key(key: str | None) -> str:
    """Valida el encabezado Idempotency-Key: obligatorio, de 8 a 128 caracteres visibles."""
    if key is None or not (MIN_KEY_LENGTH <= len(key) <= MAX_KEY_LENGTH) or not key.isprintable():
        raise ProblemError(
            "validation-error",
            detail="Idempotency-Key es obligatoria y debe tener entre 8 y 128 caracteres.",
            extensions={
                "errors": [{"loc": ["header", "Idempotency-Key"], "msg": "Falta o es inválida"}]
            },
        )
    if any(c.isspace() for c in key):
        raise ProblemError(
            "validation-error",
            detail="Idempotency-Key no puede contener espacios.",
            extensions={"errors": [{"loc": ["header", "Idempotency-Key"], "msg": "Inválida"}]},
        )
    return key


def fingerprint(path: str, body: Any) -> str:
    """SHA-256 de la ruta concreta y del cuerpo normalizado (orden de claves y espacios)."""
    normalized = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(f"{path}\n{normalized}".encode()).hexdigest()


def begin(
    conn: Conn,
    *,
    user_id: str,
    key: str,
    operation: str,
    path: str,
    body: Any,
) -> StoredResponse | None:
    """Reserva la clave. Devuelve el recibo guardado si es una repetición, o None si es nueva."""
    fp = fingerprint(path, body)
    try:
        if repo.insert_provisional(conn, user_id, key, operation, fp):
            return None
        row = repo.get(conn, user_id, key)
        if row is not None and row["expired"]:
            # Vencida y todavía sin limpiar: se trata como una clave nueva.
            repo.delete(conn, user_id, key)
            if repo.insert_provisional(conn, user_id, key, operation, fp):
                return None
            row = repo.get(conn, user_id, key)
    except LockBusy as exc:
        raise ProblemError(
            "idempotency-key-in-progress",
            detail="Otra petición con la misma Idempotency-Key se está procesando.",
            headers={"Retry-After": "1"},
        ) from exc
    if row is None or row["response_status"] == repo.PROVISIONAL_STATUS:
        raise ProblemError("idempotency-key-in-progress", headers={"Retry-After": "1"})
    if row["request_fingerprint"] != fp:
        raise ProblemError(
            "idempotency-key-mismatch",
            detail="La Idempotency-Key ya se usó con otra petición.",
        )
    return StoredResponse(
        status=int(row["response_status"]),
        location=row["response_location"],
        body=dict(row["response_body"]),
        replayed=True,
    )


def finish(conn: Conn, *, user_id: str, key: str, response: StoredResponse) -> StoredResponse:
    repo.complete(conn, user_id, key, response.status, response.location, response.body)
    return response


def purge_expired(conn: Conn) -> int:
    return repo.delete_expired(conn)
