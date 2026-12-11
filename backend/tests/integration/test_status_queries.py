"""Consultas con el estado proyectado según el tiempo (T082)."""

from __future__ import annotations

from typing import Any

import httpx

from tests.support import auth
from tests.support.factories import create_match, expire_reservation, seat
from tests.support.flows import hold, process_payments, purchase

FAN = {"Authorization": f"Bearer {auth.fan('fan-1')}"}


def test_pending_purchase_shows_seats_amount_and_expiry(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    hold_resp = hold(client, "fan-1", match.id, [seat(number=1), seat(zone="General", number=1)])
    rid = hold_resp.json()["reservation_id"]
    pid = purchase(client, "fan-1", rid).json()["purchase_id"]
    body = client.get(f"/v1/purchases/{pid}", headers=FAN).json()
    assert body["status"] == "PENDING"
    assert body["amount"] == "330.00"
    assert len(body["seats"]) == 2
    assert body["reservation_expires_at"] == hold_resp.json()["expires_at"]
    assert body["refund_status"] == "NOT_REQUIRED"


def test_final_states_show_reason_and_refund(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    pid = purchase(client, "fan-1", rid, token="tok_decline").json()["purchase_id"]
    process_payments()
    body = client.get(f"/v1/purchases/{pid}", headers=FAN).json()
    assert body["status"] == "REJECTED"
    assert body["status_reason"] == "PAYMENT_DECLINED"
    assert body["finalized_at"] is not None


def test_expired_reservation_never_active(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    expire_reservation(db, rid)
    body = client.get(f"/v1/reservations/{rid}", headers=FAN).json()
    assert body["status"] == "EXPIRED"
    listed = client.get("/v1/reservations?status=ACTIVE", headers=FAN).json()
    assert listed["items"] == []


def test_pending_purchase_with_expired_reservation_is_expired(
    client: httpx.Client, db: Any
) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    pid = purchase(client, "fan-1", rid).json()["purchase_id"]
    expire_reservation(db, rid)
    body = client.get(f"/v1/purchases/{pid}", headers=FAN).json()
    assert body["status"] == "EXPIRED"
    assert body["status_reason"] == "RESERVATION_EXPIRED"


def test_reservation_lists_all_purchases(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    purchase(client, "fan-1", rid, token="tok_decline")
    process_payments()
    purchase(client, "fan-1", rid, token="tok_approve")
    body = client.get(f"/v1/reservations/{rid}", headers=FAN).json()
    assert [p["status"] for p in body["purchases"]] == ["REJECTED", "PENDING"]
