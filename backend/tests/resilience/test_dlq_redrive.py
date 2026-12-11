"""DLQ y reproceso sin duplicar cobros (T126)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.integrations import payment_gateway
from app.integrations.sqs import get_client
from app.services import outbox
from scripts.local_sqs_poller import poll_once
from tests.support.factories import count, create_match, one, seat
from tests.support.flows import drain_queue, hold, purchase, queue_url

pytestmark = pytest.mark.resilience


def _dlq_messages() -> list[dict[str, Any]]:
    client = get_client()
    resp = client.receive_message(
        QueueUrl=queue_url() + "-dlq",
        MaxNumberOfMessages=10,
        WaitTimeSeconds=1,
        MessageAttributeNames=["All"],
    )
    return [dict(m) for m in resp.get("Messages", [])]


def test_timeout_goes_to_dlq_and_redrive_charges_once(
    client: httpx.Client, db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    pid = purchase(client, "fan-1", rid, token="tok_timeout").json()["purchase_id"]
    outbox.relay_once(sleep=lambda _: None)
    # 3 recepciones fallidas; la siguiente recepción la redirige a la DLQ.
    for _ in range(4):
        poll_once(queue_url(), wait_seconds=1, retry_visibility=0)
    dlq = _dlq_messages()
    assert len(dlq) == 1
    assert drain_queue() == []
    assert one(db, "SELECT status FROM purchases WHERE id = %s", pid)["status"] == "PENDING"

    # Se corrige la causa (la pasarela vuelve a responder) y se reenvía desde la DLQ, dos veces.
    original = payment_gateway._BEHAVIOR.copy()
    monkeypatch.setitem(payment_gateway._BEHAVIOR, "tok_timeout", "approve")
    sqs = get_client()
    for m in dlq:
        for _ in range(2):
            sqs.send_message(
                QueueUrl=queue_url(),
                MessageBody=m["Body"],
                MessageAttributes={
                    k: {"DataType": v["DataType"], "StringValue": v["StringValue"]}
                    for k, v in m["MessageAttributes"].items()
                },
            )
        sqs.delete_message(QueueUrl=queue_url() + "-dlq", ReceiptHandle=m["ReceiptHandle"])
    for _ in range(3):
        poll_once(queue_url(), wait_seconds=1, retry_visibility=0)
    assert one(db, "SELECT status FROM purchases WHERE id = %s", pid)["status"] == "CONFIRMED"
    assert payment_gateway.approved_charges(pid) == 1
    assert count(db, "tickets", "purchase_id = %s", pid) == 1
    assert original["tok_timeout"] == "timeout"
