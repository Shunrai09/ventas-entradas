"""Reservas: apartar, consultar y listar."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response

from app.routers.common import (
    AUTH_ERRORS,
    CursorParam,
    IdempotencyKey,
    LimitParam,
    problem_responses,
    receipt_response,
)
from app.schemas.common import ReservationStatusName
from app.schemas.reservations import (
    HoldRequest,
    ReservationPage,
    ReservationReceipt,
    ReservationStatus,
)
from app.security import CurrentUser, FanUser
from app.services import idempotency
from app.services import reservations as service

router = APIRouter(prefix="/v1", tags=["reservas"])


@router.post(
    "/matches/{matchId}/reservations",
    status_code=201,
    response_model=ReservationReceipt,
    summary="Apartar de 1 a 4 asientos por 5 minutos",
    description=(
        "Todo o nada. Exige un acceso vigente de la sala de espera. Location apunta a la reserva; "
        "el estado vivo se consulta con GET."
    ),
    responses={
        201: {"headers": {"Location": {"schema": {"type": "string"}}}},
        **problem_responses(*AUTH_ERRORS, 404, 409, 422),
    },
)
def hold(
    request: Request,
    matchId: UUID,  # noqa: N803 - nombre del contrato
    body: HoldRequest,
    user: FanUser,
    key: IdempotencyKey,
) -> Response:
    result = service.hold_seats(
        user=user,
        match_id=matchId,
        request=body,
        key=idempotency.validate_key(key),
        path=request.url.path,
    )
    return receipt_response(result)


def _dump(model: ReservationStatus, is_admin: bool) -> dict[str, object]:
    return model.model_dump(mode="json", exclude=None if is_admin else {"user_id"})


@router.get(
    "/reservations/{reservationId}",
    response_model=ReservationStatus,
    summary="Estado de la reserva (dueño o administrador)",
    responses=problem_responses(*AUTH_ERRORS, 404),
)
def get_reservation(reservationId: UUID, user: CurrentUser) -> JSONResponse:  # noqa: N803
    status = service.get_reservation(user=user, reservation_id=reservationId)
    return JSONResponse(content=_dump(status, user.is_admin))


@router.get(
    "/reservations",
    response_model=ReservationPage,
    summary="Listado de reservas",
    description="El aficionado ve solo las suyas; el administrador puede filtrar por user_id.",
    responses=problem_responses(*AUTH_ERRORS, 422),
)
def list_reservations(
    user: CurrentUser,
    match_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[ReservationStatusName | None, Query()] = None,
    user_id: Annotated[str | None, Query(max_length=128)] = None,
    cursor: CursorParam = None,
    limit: LimitParam = 20,
) -> JSONResponse:
    page = service.list_reservations(
        user=user, match_id=match_id, status=status, user_id=user_id, cursor=cursor, limit=limit
    )
    return JSONResponse(
        content={
            "items": [_dump(i, user.is_admin) for i in page.items],
            "next_cursor": page.next_cursor,
        }
    )
