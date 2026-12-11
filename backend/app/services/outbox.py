"""Relé del outbox hacia SQS (research R13), en tres pasos:

1. Reclamar hasta 100 eventos en una transacción (FOR UPDATE SKIP LOCKED y claimed_until).
2. Enviarlos a SQS sin ninguna transacción abierta, con reintentos de 1, 2 y 4 s.
3. Marcar como enviados, en otra transacción, los que SQS aceptó.

Si el proceso cae entre 2 y 3, los eventos se reenvían cuando vence claimed_until: la entrega es al
menos una vez y el consumidor es idempotente (Principio III).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from aws_lambda_powertools.metrics import MetricUnit

from app.config import get_settings
from app.db import Conn, transaction
from app.integrations import sqs
from app.observability import emit_metric, logger
from app.repositories import outbox as repo
from app.schemas.common import iso
from app.services.retry import run_with_retries

CLAIM_LIMIT = 100
CLAIM_SECONDS = 30


@dataclass
class RelayResult:
    claimed: int
    sent: int


def enqueue(
    conn: Conn,
    *,
    event_type: str,
    aggregate_id: UUID,
    data: dict[str, Any],
    correlation_id: str,
) -> None:
    """Agrega un evento al outbox dentro de la transacción de negocio."""
    repo.insert(
        conn,
        event_type=event_type,
        aggregate_id=aggregate_id,
        payload=data,
        correlation_id=correlation_id,
    )


def _message(row: dict[str, Any]) -> dict[str, Any]:
    body = {
        "event_id": str(row["event_id"]),
        "event_type": row["event_type"],
        "occurred_at": iso(row["created_at"]),
        "correlation_id": row["correlation_id"],
        "data": row["payload"],
    }
    return {
        "id": str(row["id"]),
        "body": json.dumps(body, separators=(",", ":")),
        "event_type": row["event_type"],
        "correlation_id": row["correlation_id"],
    }


def claim() -> list[dict[str, Any]]:
    with transaction("worker") as conn:
        return [dict(r) for r in repo.claim(conn, limit=CLAIM_LIMIT, claim_seconds=CLAIM_SECONDS)]


def send(rows: list[dict[str, Any]], sleep: Callable[[float], None] | None = None) -> list[int]:
    """Envía sin transacción abierta. Devuelve los id que SQS aceptó."""
    queue_url = get_settings().payments_queue_url
    accepted: list[int] = []
    for start in range(0, len(rows), sqs.MAX_BATCH):
        chunk = [_message(r) for r in rows[start : start + sqs.MAX_BATCH]]

        def _send(batch: list[dict[str, Any]] = chunk) -> list[str]:
            return sqs.send_batch(queue_url, batch)

        try:
            ids = run_with_retries(_send, dependency="sqs", sleep=sleep)
        except Exception:
            # Reintentos agotados: las filas se vuelven a reclamar cuando vence claimed_until.
            logger.exception("No se pudo publicar en SQS", extra={"events": len(chunk)})
            continue
        accepted.extend(int(i) for i in ids)
    return accepted


def mark_sent(ids: list[int]) -> int:
    with transaction("worker") as conn:
        return repo.mark_sent(conn, ids)


def report_backlog() -> None:
    with transaction("worker") as conn:
        row = repo.backlog(conn)
    emit_metric("OutboxBacklog", float(row["pending"]))
    emit_metric("OutboxOldestAgeSeconds", float(row["oldest_age_seconds"]), MetricUnit.Seconds)


def relay_once(sleep: Callable[[float], None] | None = None) -> RelayResult:
    rows = claim()
    sent_ids = send(rows, sleep=sleep) if rows else []
    if sent_ids:
        mark_sent(sent_ids)
    report_backlog()
    return RelayResult(claimed=len(rows), sent=len(sent_ids))
