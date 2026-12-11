"""Compras: confirmar (202), consultar y listar."""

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
from app.schemas.common import PurchaseStatusName
from app.schemas.purchases import PurchasePage, PurchaseReceipt, PurchaseRequest, PurchaseStatus
from app.security import CurrentUser, FanUser
from app.services import idempotency
from app.services import purchases as service

router = APIRouter(prefix="/v1", tags=["compras"])


@router.post(
    "/reservations/{reservationId}/purchases",
    status_code=202,
    response_model=PurchaseReceipt,
    summary="Confirmar la compra de una reserva",
    description=(
        "Acepta la compra (202) y la cobra de forma asíncrona. Location apunta a la compra; el "
        "estado se consulta con GET."
    ),
    responses={
        202: {"headers": {"Location": {"schema": {"type": "string"}}}},
        **problem_responses(*AUTH_ERRORS, 404, 409, 422),
    },
)
def purchase(
    request: Request,
    reservationId: UUID,  # noqa: N803 - nombre del contrato
    body: PurchaseRequest,
    user: FanUser,
    key: IdempotencyKey,
) -> Response:
    result = service.request_purchase(
        user=user,
        reservation_id=reservationId,
        request=body,
        key=idempotency.validate_key(key),
        path=request.url.path,
    )
    return receipt_response(result)


def _dump(model: PurchaseStatus, is_admin: bool) -> dict[str, object]:
    return model.model_dump(mode="json", exclude=None if is_admin else {"user_id"})


@router.get(
    "/purchases/{purchaseId}",
    response_model=PurchaseStatus,
    summary="Estado de la compra (dueño o administrador)",
    responses=problem_responses(*AUTH_ERRORS, 404),
)
def get_purchase(purchaseId: UUID, user: CurrentUser) -> JSONResponse:  # noqa: N803
    status = service.get_purchase(user=user, purchase_id=purchaseId)
    return JSONResponse(content=_dump(status, user.is_admin))


@router.get(
    "/purchases",
    response_model=PurchasePage,
    summary="Listado de compras",
    description="El aficionado ve solo las suyas; el administrador puede filtrar por user_id.",
    responses=problem_responses(*AUTH_ERRORS, 422),
)
def list_purchases(
    user: CurrentUser,
    match_id: Annotated[UUID | None, Query()] = None,
    status: Annotated[PurchaseStatusName | None, Query()] = None,
    user_id: Annotated[str | None, Query(max_length=128)] = None,
    cursor: CursorParam = None,
    limit: LimitParam = 20,
) -> JSONResponse:
    page = service.list_purchases(
        user=user, match_id=match_id, status=status, user_id=user_id, cursor=cursor, limit=limit
    )
    return JSONResponse(
        content={
            "items": [_dump(i, user.is_admin) for i in page.items],
            "next_cursor": page.next_cursor,
        }
    )
