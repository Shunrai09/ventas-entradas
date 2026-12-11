"""Procesa los eventos de la cola payments (contracts/queue-events.md, research R12).

- purchase.requested: marca el intento en una transacción corta, cobra fuera de toda transacción
  (clave = purchase_id, reintentos de 1, 2 y 4 s) y aplica el resultado en otra transacción.
- refund.requested: revierte con la clave refund:{purchase_id} y deja REFUNDED.

Los duplicados son inocuos: transiciones condicionales y la clave de la pasarela.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from aws_lambda_powertools.metrics import MetricUnit

from app.db import transaction
from app.integrations import payment_gateway
from app.observability import emit_metric, logger
from app.repositories import purchases as purchases_repo
from app.services import purchases as purchases_service
from app.services.retry import run_with_retries

EVENT_TYPES = ("purchase.requested", "refund.requested")
REFUND_REASONS = ("APPROVED_AFTER_EXPIRY", "UNCERTAIN_CHARGE")


class InvalidMessage(ValueError):
    """El mensaje no cumple contracts/queue-events.md."""


@dataclass(frozen=True)
class Envelope:
    event_id: UUID
    event_type: str
    correlation_id: str
    purchase_id: UUID
    data: dict[str, Any]


def parse(body: str) -> Envelope:
    try:
        raw = json.loads(body)
        if not isinstance(raw, dict):
            raise InvalidMessage("El cuerpo no es un objeto JSON")
        event_type = raw["event_type"]
        if event_type not in EVENT_TYPES:
            raise InvalidMessage(f"Tipo de evento desconocido: {event_type}")
        data = raw["data"]
        if not isinstance(data, dict):
            raise InvalidMessage("data no es un objeto")
        if event_type == "refund.requested" and data.get("reason") not in REFUND_REASONS:
            raise InvalidMessage("Motivo de reembolso inválido")
        return Envelope(
            event_id=UUID(str(raw["event_id"])),
            event_type=event_type,
            correlation_id=str(raw["correlation_id"]),
            purchase_id=UUID(str(data["purchase_id"])),
            data=data,
        )
    except InvalidMessage:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise InvalidMessage("El mensaje no cumple el contrato") from exc


def process(body: str, sleep: Callable[[float], None] | None = None) -> str:
    envelope = parse(body)
    logger.append_keys(event_id=str(envelope.event_id), purchase_id=str(envelope.purchase_id))
    try:
        if envelope.event_type == "purchase.requested":
            return _process_purchase(envelope.purchase_id, sleep)
        return _process_refund(envelope.purchase_id, sleep)
    finally:
        logger.remove_keys(["event_id", "purchase_id"])


def _on_retry(_attempt: int, _exc: BaseException) -> None:
    emit_metric("PaymentRetries")


def _process_purchase(purchase_id: UUID, sleep: Callable[[float], None] | None) -> str:
    with transaction("worker") as conn:
        info = purchases_repo.mark_attempted(conn, purchase_id)
    if info is None:
        logger.info("La compra ya no está PENDING; sin cambios")
        return "UNCHANGED"
    token = str(info["payment_token"])
    started = time.perf_counter()
    result = run_with_retries(
        lambda: payment_gateway.charge(key=str(purchase_id), token=token, amount=info["amount"]),
        dependency="payment_gateway",
        sleep=sleep,
        on_retry=_on_retry,
    )
    emit_metric("PaymentLatencyMs", (time.perf_counter() - started) * 1000, MetricUnit.Milliseconds)
    return purchases_service.apply_payment_result_safe(
        purchase_id, approved=result.approved, reference=result.reference, reason=result.reason
    )


def _process_refund(purchase_id: UUID, sleep: Callable[[float], None] | None) -> str:
    with transaction("worker") as conn:
        status = purchases_repo.refund_status(conn, purchase_id)
    if status != "PENDING":
        logger.info("El reembolso no está pendiente; sin cambios")
        return "UNCHANGED"
    run_with_retries(
        lambda: payment_gateway.refund(key=f"refund:{purchase_id}", charge_key=str(purchase_id)),
        dependency="payment_gateway",
        sleep=sleep,
        on_retry=_on_retry,
    )
    with transaction("worker") as conn:
        changed = purchases_repo.mark_refunded(conn, purchase_id)
    if changed:
        emit_metric("RefundsCompleted")
        logger.info("Reembolso completado")
    return "REFUNDED" if changed else "UNCHANGED"
