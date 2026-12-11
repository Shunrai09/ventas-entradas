"""Modelos de las reservas (contracts/http-api.md, Reservas)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import (
    Money,
    ReservationStatusName,
    StrictModel,
    UtcDateTime,
)

MAX_SEATS_PER_REQUEST = 4


class SeatRef(StrictModel):
    zone: Annotated[str, Field(min_length=1, max_length=50, examples=["Tribuna"])]
    row: Annotated[str, Field(min_length=1, max_length=10, examples=["A"])]
    number: Annotated[int, Field(gt=0, le=100000, examples=[1])]


class HoldRequest(StrictModel):
    seats: Annotated[list[SeatRef], Field(min_length=1, max_length=MAX_SEATS_PER_REQUEST)]

    @field_validator("seats")
    @classmethod
    def _no_duplicates(cls, seats: list[SeatRef]) -> list[SeatRef]:
        keys = [(s.zone, s.row, s.number) for s in seats]
        if len(set(keys)) != len(keys):
            raise ValueError("Hay asientos repetidos en el pedido")
        return seats


class SeatOut(BaseModel):
    zone: str
    row: str
    number: int
    price: Money


class ReservationReceipt(BaseModel):
    """Recibo inmutable del 201: sin estado (research R10)."""

    reservation_id: UUID
    match_id: UUID
    seats: list[SeatOut]
    amount: Money
    created_at: UtcDateTime
    expires_at: UtcDateTime


class PurchaseLink(BaseModel):
    purchase_id: UUID
    status: str
    url: str


class ReservationStatus(BaseModel):
    reservation_id: UUID
    match_id: UUID
    user_id: str | None = Field(default=None, description="Solo para el administrador")
    status: ReservationStatusName
    seats: list[SeatOut]
    amount: Money
    created_at: UtcDateTime
    expires_at: UtcDateTime
    purchases: list[PurchaseLink]
    server_time: UtcDateTime


class ReservationPage(BaseModel):
    items: list[ReservationStatus]
    next_cursor: str | None = None
