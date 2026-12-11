"""Relé del outbox contra ElasticMQ (T045)."""

from __future__ import annotations

import json
import uuid

import pytest

from app.db import transaction
from app.integrations import sqs
from app.services import outbox
from app.services.retry import TransientError
from tests.support.concurrency import run_functions
from tests.support.flows import drain_queue


def _enqueue(n: int, cid: str = "cid-outbox") -> list[uuid.UUID]:
    ids = []
    with transaction("worker") as conn:
        for _ in range(n):
            pid = uuid.uuid4()
            ids.append(pid)
            outbox.enqueue(
                conn,
                event_type="purchase.requested",
                aggregate_id=pid,
                data={"purchase_id": str(pid), "reservation_id": str(uuid.uuid4())},
                correlation_id=cid,
            )
    return ids


def test_events_follow_the_contract(db) -> None:  # type: ignore[no-untyped-def]
    ids = _enqueue(3)
    result = outbox.relay_once(sleep=lambda _: None)
    assert result.sent == 3
    messages = drain_queue()
    assert len(messages) == 3
    for m in messages:
        body = json.loads(m["Body"])
        assert set(body) == {"event_id", "event_type", "occurred_at", "correlation_id", "data"}
        assert body["event_type"] == "purchase.requested"
        assert uuid.UUID(body["data"]["purchase_id"]) in ids
        assert "payment_token" not in m["Body"]
        attrs = m["MessageAttributes"]
        assert attrs["event_type"]["StringValue"] == "purchase.requested"
        assert attrs["correlation_id"]["StringValue"] == "cid-outbox"
    assert db.execute("SELECT count(*) AS n FROM outbox WHERE sent_at IS NULL").fetchone()["n"] == 0


def test_two_relays_publish_each_event_once(db) -> None:  # type: ignore[no-untyped-def]
    _enqueue(150)
    run_functions([lambda: outbox.relay_once(sleep=lambda _: None)] * 2)
    outbox.relay_once(sleep=lambda _: None)
    messages = drain_queue()
    event_ids = [json.loads(m["Body"])["event_id"] for m in messages]
    assert len(event_ids) == 150
    assert len(set(event_ids)) == 150


def test_crash_between_send_and_mark_resends(db) -> None:  # type: ignore[no-untyped-def]
    _enqueue(1)
    rows = outbox.claim()
    outbox.send(rows, sleep=lambda _: None)  # "cae" antes de marcar
    assert outbox.relay_once(sleep=lambda _: None).claimed == 0  # sigue reclamado
    db.execute("UPDATE outbox SET claimed_until = now() - interval '1 second'")
    assert outbox.relay_once(sleep=lambda _: None).sent == 1
    messages = drain_queue()
    assert len(messages) == 2  # al menos una vez: el consumidor es idempotente
    assert len({json.loads(m["Body"])["event_id"] for m in messages}) == 1


def test_transient_sqs_failure_is_retried(monkeypatch: pytest.MonkeyPatch, db) -> None:  # type: ignore[no-untyped-def]
    _enqueue(1)
    real = sqs.send_batch
    calls = {"n": 0}

    def flaky(url: str, messages: list[dict[str, str]]) -> list[str]:
        calls["n"] += 1
        if calls["n"] <= 2:
            raise TransientError("SQS 503")
        return real(url, messages)

    monkeypatch.setattr(sqs, "send_batch", flaky)
    waits: list[float] = []
    assert outbox.relay_once(sleep=waits.append).sent == 1
    assert waits == [1.0, 2.0]
    assert len(drain_queue()) == 1


def test_exhausted_retries_publish_on_later_claim(monkeypatch: pytest.MonkeyPatch, db) -> None:  # type: ignore[no-untyped-def]
    _enqueue(1)
    real = sqs.send_batch

    def down(url: str, messages: list[dict[str, str]]) -> list[str]:
        raise TransientError("SQS caído")

    monkeypatch.setattr(sqs, "send_batch", down)
    waits: list[float] = []
    assert outbox.relay_once(sleep=waits.append).sent == 0
    assert waits == [1.0, 2.0, 4.0]
    monkeypatch.setattr(sqs, "send_batch", real)
    db.execute("UPDATE outbox SET claimed_until = now() - interval '1 second'")
    assert outbox.relay_once(sleep=lambda _: None).sent == 1
    assert len(drain_queue()) == 1
