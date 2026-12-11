"""Sala de espera: ingresar, consultar el turno y el listado del administrador."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import JSONResponse, Response

from app.routers.common import (
    AUTH_ERRORS,
    CursorParam,
    IdempotencyKey,
    LimitParam,
    problem_responses,
    receipt_response,
)
from app.schemas.common import StrictModel, TurnStateName
from app.schemas.turns import TurnPage, TurnReceipt, TurnStatus
from app.security import AdminUser, CurrentUser, FanUser
from app.services import idempotency
from app.services import waiting_room as service

router = APIRouter(prefix="/v1/matches/{matchId}/turns", tags=["sala de espera"])


class JoinRequest(StrictModel):
    """Cuerpo vacío."""


@router.post(
    "",
    status_code=201,
    response_model=TurnReceipt,
    summary="Ingresar a la sala de espera",
    description=(
        "Crea un turno (201) o devuelve el vigente (200). Location apunta al turno y Retry-After "
        "indica cuándo consultar. Ingresar no reserva asientos ni asegura entradas."
    ),
    responses={
        201: {
            "headers": {
                "Location": {"schema": {"type": "string"}},
                "Retry-After": {"schema": {"type": "integer"}},
            }
        },
        200: {"description": "Ya tenía un turno vigente", "model": TurnReceipt},
        **problem_responses(*AUTH_ERRORS, 404, 409, 422),
    },
)
def join(
    request: Request,
    matchId: UUID,  # noqa: N803 - nombre del contrato
    user: FanUser,
    key: IdempotencyKey,
    body: Annotated[JoinRequest | None, Body()] = None,
) -> Response:
    result = service.join(
        match_id=matchId,
        user_id=user.sub,
        key=idempotency.validate_key(key),
        path=request.url.path,
    )
    if result.retry_after:
        result.response.headers["Retry-After"] = str(result.retry_after)
    return receipt_response(result.response)


@router.get(
    "/{turnId}",
    response_model=TurnStatus,
    summary="Estado del turno (solo el dueño)",
    responses=problem_responses(*AUTH_ERRORS, 404),
)
def get_turn(
    matchId: UUID,  # noqa: N803
    turnId: UUID,  # noqa: N803
    user: CurrentUser,
) -> JSONResponse:
    status = service.get_turn(match_id=matchId, turn_id=turnId, user_id=user.sub)
    headers = {}
    if status.state == "WAITING" and status.retry_after_seconds:
        headers["Retry-After"] = str(status.retry_after_seconds)
    return JSONResponse(content=status.model_dump(mode="json"), headers=headers)


@router.get(
    "",
    response_model=TurnPage,
    summary="Resumen y listado de turnos (administrador)",
    responses=problem_responses(*AUTH_ERRORS, 404, 422),
)
def list_turns(
    matchId: UUID,  # noqa: N803
    _admin: AdminUser,
    state: Annotated[TurnStateName | None, Query()] = None,
    cursor: CursorParam = None,
    limit: LimitParam = 20,
) -> TurnPage:
    return service.list_turns(match_id=matchId, state=state, cursor=cursor, limit=limit)
