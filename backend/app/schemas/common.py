"""Modelos comunes: base estricta, páginas, cursores y Problem Details para OpenAPI."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, WithJsonSchema

from app.problems import ProblemError

T = TypeVar("T")

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def _iso_required(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


# Fecha en RFC 3339 y UTC, con "Z" (contracts/http-api.md, Convenciones).
UtcDateTime = Annotated[
    datetime,
    PlainSerializer(_iso_required, return_type=str),
    WithJsonSchema({"type": "string", "format": "date-time"}),
]

# Montos como decimal en texto, con dos decimales.
Money = Annotated[
    Decimal,
    PlainSerializer(lambda v: money(v), return_type=str),
    WithJsonSchema({"type": "string", "pattern": r"^\d+\.\d{2}$", "examples": ["250.00"]}),
]

Limit = Annotated[int, Field(ge=1, le=MAX_LIMIT)]

ReservationStatusName = Literal["ACTIVE", "CONFIRMED", "EXPIRED", "CANCELLED"]
PurchaseStatusName = Literal["PENDING", "CONFIRMED", "REJECTED", "EXPIRED"]
TurnStateName = Literal["WAITING", "ADMITTED", "ENDED"]


class StrictModel(BaseModel):
    """Entrada estricta: un campo desconocido produce 422 (extra="forbid")."""

    model_config = ConfigDict(extra="forbid")


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: str | None = None


class ProblemDetails(BaseModel):
    """application/problem+json (RFC 9457), con los campos de extensión de cada tipo."""

    model_config = ConfigDict(extra="allow")

    type: str = Field(examples=["/problems/seat-unavailable"])
    title: str
    status: int
    detail: str
    instance: str
    next_step: str | None = None
    correlation_id: str | None = None


def encode_cursor(values: dict[str, Any]) -> str:
    raw = json.dumps(values, separators=(",", ":"), sort_keys=True).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None, keys: tuple[str, ...]) -> dict[str, Any] | None:
    """Decodifica un cursor opaco; uno alterado o con otra forma da 422."""
    if cursor is None:
        return None
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()))
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise _bad_cursor() from exc
    if not isinstance(data, dict) or set(data) != set(keys):
        raise _bad_cursor()
    return data


def _bad_cursor() -> ProblemError:
    return ProblemError(
        "validation-error",
        detail="El cursor no es válido.",
        extensions={"errors": [{"loc": ["query", "cursor"], "msg": "Cursor inválido"}]},
    )


def iso(dt: datetime | None) -> str | None:
    """Fecha en RFC 3339, en UTC."""
    if dt is None:
        return None
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def money(value: Decimal | int | float | str) -> str:
    """Monto como decimal en texto, con dos decimales."""
    return f"{Decimal(str(value)).quantize(Decimal('0.01'))}"


def parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))
