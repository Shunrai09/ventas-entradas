"""Utilidades comunes de los routers: respuestas de error documentadas y encabezados."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import Header, Query
from fastapi.responses import Response

from app.problems import PROBLEM_CONTENT_TYPE
from app.schemas.common import ProblemDetails
from app.services.idempotency import StoredResponse

_DESCRIPTIONS = {
    401: "No autenticado (unauthorized), con WWW-Authenticate: Bearer",
    403: "Sin permiso (forbidden o waiting-room-access-required)",
    404: "No encontrado (not-found)",
    409: "Conflicto con el estado actual",
    422: "Entrada inválida (validation-error o idempotency-key-mismatch)",
    429: "Demasiadas peticiones (rate-limited), con Retry-After",
    500: "Error interno (internal-error), sin trazas",
    503: "Servicio no disponible (service-unavailable), con Retry-After",
}


def problem_responses(*codes: int) -> dict[int | str, dict[str, Any]]:
    """Respuestas de error de OpenAPI como application/problem+json."""
    return {
        code: {
            "description": _DESCRIPTIONS[code],
            "model": ProblemDetails,
            "content": {PROBLEM_CONTENT_TYPE: {}},
        }
        for code in codes
    }


AUTH_ERRORS = (401, 403, 429, 500, 503)


def receipt_response(result: StoredResponse) -> Response:
    """Recibo con las claves ordenadas: la repetición devuelve exactamente los mismos bytes,
    aunque jsonb haya reordenado las claves al guardarlo."""
    headers = dict(result.headers)
    if result.location:
        headers["Location"] = result.location
    if result.replayed:
        headers["Idempotent-Replayed"] = "true"
    content = json.dumps(result.body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return Response(
        status_code=result.status,
        content=content,
        headers=headers,
        media_type="application/json",
    )


IdempotencyKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
        description="Obligatoria en todo POST: de 8 a 128 caracteres (se recomienda un UUID).",
    ),
]

CursorParam = Annotated[str | None, Query(description="Cursor opaco de la página anterior")]
LimitParam = Annotated[int, Query(ge=1, le=100, description="Tamaño de página (1 a 100)")]
