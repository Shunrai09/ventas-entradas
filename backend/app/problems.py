"""Catálogo de Problem Details (RFC 9457) de contracts/http-api.md.

Este módulo no depende de FastAPI: los services lanzan ProblemError y app/main.py lo convierte en
una respuesta application/problem+json.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PROBLEM_CONTENT_TYPE = "application/problem+json"


@dataclass(frozen=True)
class ProblemType:
    code: str
    title: str
    status: int
    next_step: str


_CATALOG: dict[str, ProblemType] = {
    p.code: p
    for p in (
        ProblemType("unauthorized", "No autenticado", 401, "Iniciar sesión otra vez."),
        ProblemType("forbidden", "Sin permiso", 403, "Ninguno."),
        ProblemType(
            "waiting-room-access-required",
            "Se necesita un acceso vigente de la sala de espera",
            403,
            "Ingresar a la sala o esperar el turno.",
        ),
        ProblemType("not-found", "No encontrado", 404, "Revisar el identificador."),
        ProblemType("seat-unavailable", "Asiento no disponible", 409, "Elegir otros asientos."),
        ProblemType(
            "active-reservation-exists",
            "Ya hay una reserva activa en el partido",
            409,
            "Completar o esperar la reserva actual.",
        ),
        ProblemType(
            "ticket-limit-exceeded",
            "Se superaría el tope de 4 entradas",
            409,
            "Ninguno.",
        ),
        ProblemType(
            "ticket-limit-reached",
            "Ya tiene el tope de 4 entradas del partido",
            409,
            "Ninguno.",
        ),
        ProblemType(
            "reservation-expired",
            "La reserva venció",
            409,
            "Volver a la sala y apartar de nuevo.",
        ),
        ProblemType(
            "reservation-not-active",
            "La reserva ya no está activa",
            409,
            "Consultar la compra existente.",
        ),
        ProblemType(
            "purchase-already-exists",
            "Ya hay una compra en curso o confirmada para esta reserva",
            409,
            "Consultar purchase_url.",
        ),
        ProblemType(
            "idempotency-key-in-progress",
            "La misma Idempotency-Key todavía se está procesando",
            409,
            "Reintentar en unos segundos.",
        ),
        ProblemType(
            "idempotency-key-mismatch",
            "La Idempotency-Key ya se usó con otro cuerpo",
            422,
            "Usar una clave nueva.",
        ),
        ProblemType(
            "method-not-allowed",
            "Método no permitido",
            405,
            "Revisar el método HTTP de la operación.",
        ),
        ProblemType("validation-error", "Entrada inválida", 422, "Corregir la petición."),
        ProblemType(
            "rate-limited",
            "Demasiadas peticiones",
            429,
            "Reintentar después de Retry-After.",
        ),
        ProblemType(
            "internal-error",
            "Error interno",
            500,
            "Reintentar o reportar el correlation_id.",
        ),
        ProblemType(
            "service-unavailable",
            "Servicio no disponible temporalmente",
            503,
            "Reintentar después de Retry-After.",
        ),
    )
}


def problem_type(code: str) -> ProblemType:
    return _CATALOG[code]


def all_problem_types() -> list[ProblemType]:
    return list(_CATALOG.values())


@dataclass
class ProblemError(Exception):
    """Rechazo que termina en un Problem Details del catálogo."""

    code: str
    detail: str | None = None
    extensions: dict[str, Any] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.code not in _CATALOG:
            raise ValueError(f"Tipo de problema desconocido: {self.code}")
        super().__init__(self.code)

    @property
    def status(self) -> int:
        return _CATALOG[self.code].status

    def body(self, *, instance: str, correlation_id: str | None) -> dict[str, Any]:
        ptype = _CATALOG[self.code]
        body: dict[str, Any] = {
            "type": f"/problems/{ptype.code}",
            "title": ptype.title,
            "status": ptype.status,
            "detail": self.detail or ptype.title,
            "instance": instance,
            "next_step": ptype.next_step,
            "correlation_id": correlation_id,
        }
        body.update(self.extensions)
        return body
