"""Modelos de las compras (contracts/http-api.md, Compras).

Ninguna respuesta lleva payment_token.
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import Money, PurchaseStatusName, StrictModel, UtcDateTime
from app.schemas.reservations import SeatOut


class PurchaseRequest(StrictModel):
    payment_token: Annotated[
        str,
        Field(
            min_length=3,
            max_length=64,
            description="Token del medio de pago simulado (research R24). Nunca se devuelve.",
            examples=["tok_approve"],
        ),
    ]


class PurchaseReceipt(BaseModel):
    """Recibo inmutable del 202: sin estado ni payment_token (research R10)."""

    purchase_id: UUID
    reservation_id: UUID
    amount: Money
    created_at: UtcDateTime


class PurchaseStatus(BaseModel):
    purchase_id: UUID
    reservation_id: UUID
    match_id: UUID
    user_id: str | None = Field(default=None, description="Solo para el administrador")
    status: PurchaseStatusName
    status_reason: str | None
    refund_status: Literal["NOT_REQUIRED", "PENDING", "REFUNDED"]
    seats: list[SeatOut]
    amount: Money
    reservation_expires_at: UtcDateTime
    created_at: UtcDateTime
    finalized_at: UtcDateTime | None
    server_time: UtcDateTime


class PurchasePage(BaseModel):
    items: list[PurchaseStatus]
    next_cursor: str | None = None
