"""Flujos por la API que reutilizan las pruebas: apartar, comprar y procesar pagos."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx

from app.config import get_settings
from app.handlers.payments_consumer import handler as consumer_handler
from app.integrations.sqs import get_client
from app.services import outbox
from tests.support import auth
from tests.support.waiting_room import admit_fan


def _no_sleep(_: float) -> None:
    return None


def hold(
    client: httpx.Client,
    sub: str,
    match_id: uuid.UUID,
    seats: list[dict[str, Any]],
    key: str | None = None,
    *,
    admit: bool = True,
) -> httpx.Response:
    """Aparta por la API. Por defecto admite antes al aficionado en la sala (US5)."""
    if admit:
        admit_fan(match_id, sub)
    return client.post(
        f"/v1/matches/{match_id}/reservations",
        json={"seats": seats},
        headers=auth.headers(sub, key=key),
    )


def purchase(
    client: httpx.Client,
    sub: str,
    reservation_id: uuid.UUID | str,
    token: str = "tok_approve",
    key: str | None = None,
) -> httpx.Response:
    return client.post(
        f"/v1/reservations/{reservation_id}/purchases",
        json={"payment_token": token},
        headers=auth.headers(sub, key=key),
    )


def queue_url() -> str:
    return get_settings().payments_queue_url


def drain_queue(max_rounds: int = 3) -> list[dict[str, Any]]:
    """Recibe y borra todos los mensajes visibles de la cola de pruebas."""
    client = get_client()
    received: list[dict[str, Any]] = []
    empty_rounds = 0
    while empty_rounds < max_rounds:
        resp = client.receive_message(
            QueueUrl=queue_url(),
            MaxNumberOfMessages=10,
            WaitTimeSeconds=0,
            MessageAttributeNames=["All"],
        )
        messages = resp.get("Messages", [])
        if not messages:
            empty_rounds += 1
            continue
        for m in messages:
            received.append(dict(m))
            client.delete_message(QueueUrl=queue_url(), ReceiptHandle=m["ReceiptHandle"])
    return received


def to_event(messages: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "Records": [
            {
                "messageId": m["MessageId"],
                "body": m["Body"],
                "messageAttributes": {
                    k: {"stringValue": v.get("StringValue"), "dataType": v.get("DataType")}
                    for k, v in (m.get("MessageAttributes") or {}).items()
                },
            }
            for m in messages
        ]
    }


def process_payments(max_loops: int = 10) -> list[dict[str, Any]]:
    """Corre el relé hacia payments-test e invoca el consumidor con cada mensaje hasta vaciar.

    Devuelve los resultados del handler. Los mensajes fallidos no se reintentan aquí.
    """
    results: list[dict[str, Any]] = []
    for _ in range(max_loops):
        relayed = outbox.relay_once(sleep=_no_sleep)
        messages = drain_queue(max_rounds=1)
        for m in messages:
            results.append(consumer_handler(to_event([m]), None))
        if relayed.claimed == 0 and not messages:
            break
    return results


def body_of(message: dict[str, Any]) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(message["Body"])
    return data
