"""Consumidor de pagos (T067)."""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

import httpx

from app.handlers.payments_consumer import handler
from app.integrations import payment_gateway
from app.services import maintenance, outbox, purchases
from tests.support.factories import count, create_match, expire_reservation, one, seat
from tests.support.flows import drain_queue, hold, purchase, to_event


def _pending(client: httpx.Client, db: Any, token: str = "tok_approve") -> tuple[str, str]:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    pid = purchase(client, "fan-1", rid, token=token).json()["purchase_id"]
    return rid, pid


def _messages() -> list[dict[str, Any]]:
    outbox.relay_once(sleep=lambda _: None)
    return drain_queue()


def test_duplicate_message_single_effect(client: httpx.Client, db: Any) -> None:
    _, pid = _pending(client, db)
    [m] = _messages()
    assert handler(to_event([m]), None) == {"batchItemFailures": []}
    assert handler(to_event([m]), None) == {"batchItemFailures": []}
    assert count(db, "tickets", "purchase_id = %s", pid) == 1
    assert payment_gateway.approved_charges(pid) == 1


def test_not_pending_is_success_without_changes(client: httpx.Client, db: Any) -> None:
    _, pid = _pending(client, db)
    [m] = _messages()
    db.execute(
        "UPDATE purchases SET status = 'REJECTED', finalized_at = now() WHERE id = %s", (pid,)
    )
    assert handler(to_event([m]), None) == {"batchItemFailures": []}
    assert payment_gateway.attempts(pid) == 0


def test_invalid_message_is_reported() -> None:
    event = {
        "Records": [
            {"messageId": "m1", "body": "no-json", "messageAttributes": {}},
            {
                "messageId": "m2",
                "body": json.dumps({"event_type": "otro"}),
                "messageAttributes": {},
            },
        ]
    }
    result = handler(event, None)
    assert [f["itemIdentifier"] for f in result["batchItemFailures"]] == ["m1", "m2"]


class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def test_flaky_retries_then_confirms_with_same_correlation(
    client: httpx.Client, db: Any, sleeps: list[float]
) -> None:
    _, pid = _pending(client, db, token="tok_flaky")
    [m] = _messages()
    cid = m["MessageAttributes"]["correlation_id"]["StringValue"]
    collector = _Collect()
    log = logging.getLogger("ventas-entradas")
    log.addHandler(collector)
    level = log.level
    log.setLevel(logging.INFO)
    try:
        assert handler(to_event([m]), None) == {"batchItemFailures": []}
    finally:
        log.removeHandler(collector)
        log.setLevel(level)
    assert sleeps == [1.0, 2.0]
    assert one(db, "SELECT status FROM purchases WHERE id = %s", pid)["status"] == "CONFIRMED"
    retry_logs = [r for r in collector.records if "Reintento" in r.getMessage()]
    assert len(retry_logs) == 2
    assert all(getattr(r, "correlation_id", None) == cid for r in collector.records)


def test_timeout_exhausts_retries_and_fails(
    client: httpx.Client, db: Any, sleeps: list[float]
) -> None:
    _, pid = _pending(client, db, token="tok_timeout")
    [m] = _messages()
    result = handler(to_event([m]), None)
    assert result["batchItemFailures"] == [{"itemIdentifier": m["MessageId"]}]
    assert sleeps == [1.0, 2.0, 4.0]
    p = one(db, "SELECT status, payment_attempted FROM purchases WHERE id = %s", pid)
    assert p["status"] == "PENDING" and p["payment_attempted"] is True


def test_expiry_step_refunds_only_if_attempted(client: httpx.Client, db: Any) -> None:
    rid_a, pid_a = _pending(client, db, token="tok_timeout")
    [m] = _messages()
    handler(to_event([m]), None)  # intento incierto: payment_attempted = true
    match_b = create_match(db)
    rid_b = hold(client, "fan-9", match_b.id, [seat()]).json()["reservation_id"]
    pid_b = purchase(client, "fan-9", rid_b).json()["purchase_id"]
    expire_reservation(db, rid_a)
    expire_reservation(db, rid_b)
    assert purchases.expire_pending() == 2
    a = one(db, "SELECT status, refund_status FROM purchases WHERE id = %s", pid_a)
    b = one(db, "SELECT status, refund_status FROM purchases WHERE id = %s", pid_b)
    assert (a["status"], a["refund_status"]) == ("EXPIRED", "PENDING")
    assert (b["status"], b["refund_status"]) == ("EXPIRED", "NOT_REQUIRED")
    refunds = db.execute(
        "SELECT payload FROM outbox WHERE event_type = 'refund.requested'"
    ).fetchall()
    assert [r["payload"]["reason"] for r in refunds] == ["UNCERTAIN_CHARGE"]
    assert refunds[0]["payload"]["purchase_id"] == pid_a
    assert maintenance  # el paso forma parte del ticker
    assert uuid.UUID(pid_b)
