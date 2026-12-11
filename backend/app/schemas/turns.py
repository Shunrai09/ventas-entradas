"""Modelos de la sala de espera (contracts/http-api.md, Sala de espera).

Ninguna respuesta afirma ni insinúa que el aficionado tiene entradas aseguradas (Principio IX).
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.schemas.common import TurnStateName, UtcDateTime


class TurnReceipt(BaseModel):
    """Recibo inmutable del ingreso: sin estado (research R10)."""

    turn_id: UUID
    match_id: UUID
    queue_number: int
    joined_at: UtcDateTime


class TurnStatus(BaseModel):
    turn_id: UUID
    match_id: UUID
    queue_number: int
    joined_at: UtcDateTime
    state: TurnStateName
    position: int | None = Field(description="Solo en WAITING; nunca aumenta")
    access_expires_at: UtcDateTime | None
    reservation_url: str | None
    ended_reason: Literal["ACCESS_EXPIRED", "PURCHASED", "RESERVATION_EXPIRED"] | None
    retry_after_seconds: int | None
    server_time: UtcDateTime


class TurnAdminItem(TurnStatus):
    user_id: str


class RoomSummary(BaseModel):
    capacity: int
    waiting_count: int
    admitted_count: int
    admitted_watermark: int


class TurnPage(BaseModel):
    summary: RoomSummary
    items: list[TurnAdminItem]
    next_cursor: str | None = None
