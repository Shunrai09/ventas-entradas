"""Idempotencia del apartado (T053)."""

from __future__ import annotations

from typing import Any

import httpx

from tests.support import auth
from tests.support.concurrency import run_concurrently
from tests.support.factories import count, create_match, seat
from tests.support.flows import hold
from tests.support.waiting_room import admit_fan


def test_same_key_same_body_replays_receipt(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    first = hold(client, "fan-1", match.id, [seat()], key="clave-apartado-1")
    second = hold(client, "fan-1", match.id, [seat()], key="clave-apartado-1")
    assert first.status_code == second.status_code == 201
    assert first.headers["Location"] == second.headers["Location"]
    assert first.json() == second.json()
    assert second.headers.get("Idempotent-Replayed") == "true"
    assert count(db, "reservations") == 1


def test_same_key_in_10_threads(base_url: str, db: Any) -> None:
    match = create_match(db)
    admit_fan(match.id, "fan-1")

    def call(c: httpx.Client, _i: int) -> httpx.Response:
        return c.post(
            f"/v1/matches/{match.id}/reservations",
            json={"seats": [seat()]},
            headers=auth.headers("fan-1", key="clave-paralela-1"),
        )

    results = run_concurrently(base_url, 10, call)
    responses = [r for r in results if isinstance(r, httpx.Response)]
    assert len(responses) == 10
    ok = [r for r in responses if r.status_code == 201]
    assert ok, [r.text for r in responses]
    receipt = ok[0].json()
    for r in responses:
        if r.status_code == 201:
            assert r.json() == receipt
        else:
            assert r.status_code == 409
            assert r.json()["type"] == "/problems/idempotency-key-in-progress"
    assert count(db, "reservations") == 1


def test_same_key_other_body_is_422(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    hold(client, "fan-1", match.id, [seat(number=1)], key="clave-cuerpo-1")
    resp = hold(client, "fan-1", match.id, [seat(number=2)], key="clave-cuerpo-1")
    assert resp.status_code == 422
    assert resp.json()["type"] == "/problems/idempotency-key-mismatch"


def test_409_does_not_store_key(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    blocker = hold(client, "fan-2", match.id, [seat()])
    assert hold(client, "fan-1", match.id, [seat()], key="clave-reintento-1").status_code == 409
    db.execute(
        "UPDATE seats SET status = 'AVAILABLE', reservation_id = NULL, hold_expires_at = NULL"
    )
    db.execute(
        "UPDATE reservations SET status = 'EXPIRED', expired_at = now(),"
        " created_at = now() - interval '301 seconds', expires_at = now() - interval '1 second'"
        " WHERE id = %s",
        (blocker.json()["reservation_id"],),
    )
    resp = hold(client, "fan-1", match.id, [seat()], key="clave-reintento-1")
    assert resp.status_code == 201


def test_same_key_other_user_creates_other_resource(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    a = hold(client, "fan-1", match.id, [seat(number=1)], key="clave-compartida")
    b = hold(client, "fan-2", match.id, [seat(number=2)], key="clave-compartida")
    assert a.status_code == b.status_code == 201
    assert a.json()["reservation_id"] != b.json()["reservation_id"]
