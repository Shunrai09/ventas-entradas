"""GET /v1/health: comprueba la conexión a PostgreSQL, sin autenticación."""

from __future__ import annotations

from fastapi import APIRouter

from app.routers.common import problem_responses
from app.services import health as health_service

router = APIRouter(prefix="/v1", tags=["salud"])


@router.get(
    "/health",
    summary="Salud del servicio",
    responses=problem_responses(503),
)
def health() -> dict[str, str]:
    health_service.check()
    return {"status": "ok"}
