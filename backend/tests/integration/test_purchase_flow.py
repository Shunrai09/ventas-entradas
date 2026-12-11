"""Flujo de compra (T066)."""

from __future__ import annotations

from typing import Any

import httpx

from app.integrations import payment_gateway
from tests.support import auth
from tests.support.factories import count, create_match, expire_reservation, one, seat
from tests.support.flows import hold, process_payments, purchase


def _hold(client: httpx.Client, db: Any, sub: str = "fan-1", n: int = 2) -> tuple[Any, str]:
    match = create_match(db)
    resp = hold(client, sub, match.id, [seat(number=i) for i in range(1, n + 1)])
    assert resp.status_code == 201, resp.text
    return match, str(resp.json()["reservation_id"])


def test_approved_before_expiry(client: httpx.Client, db: Any) -> None:
    match, rid = _hold(client, db)
    pid = purchase(client, "fan-1", rid).json()["purchase_id"]
    process_payments()
    p = one(db, "SELECT status, payment_reference FROM purchases WHERE id = %s", pid)
    assert p["status"] == "CONFIRMED" and p["payment_reference"]
    assert one(db, "SELECT status FROM reservations WHERE id = %s", rid)["status"] == "CONFIRMED"
    assert count(db, "tickets", "purchase_id = %s", pid) == 2
    assert (
        count(
            db, "seats", "reservation_id = %s AND status = 'SOLD' AND hold_expires_at IS NULL", rid
        )
        == 2
    )
    assert payment_gateway.approved_charges(pid) == 1


def test_immediate_rejections(client: httpx.Client, db: Any) -> None:
    _, rid = _hold(client, db)
    # Ajena
    assert purchase(client, "fan-2", rid).status_code == 403
    # Rol admin
    resp = client.post(
        f"/v1/reservations/{rid}/purchases",
        json={"payment_token": "tok_approve"},
        headers=auth.headers("admin-1", role="admin"),
    )
    assert resp.status_code == 403
    # Confirmada
    purchase(client, "fan-1", rid)
    process_payments()
    resp = purchase(client, "fan-1", rid)
    assert resp.status_code == 409
    assert resp.json()["type"] == "/problems/reservation-not-active"
    # Vencida
    _, rid2 = _hold(client, db, sub="fan-3")
    expire_reservation(db, rid2)
    resp = purchase(client, "fan-3", rid2)
    assert resp.status_code == 409
    assert resp.json()["type"] == "/problems/reservation-expired"
    assert "expires_at" in resp.json()


def test_declined_keeps_reservation_active(client: httpx.Client, db: Any) -> None:
    match, rid = _hold(client, db)
    pid = purchase(client, "fan-1", rid, token="tok_decline").json()["purchase_id"]
    process_payments()
    p = one(db, "SELECT status, status_reason FROM purchases WHERE id = %s", pid)
    assert p["status"] == "REJECTED" and p["status_reason"] == "PAYMENT_DECLINED"
    assert one(db, "SELECT status FROM reservations WHERE id = %s", rid)["status"] == "ACTIVE"
    other = hold(client, "fan-2", match.id, [seat(number=1)])
    assert other.status_code == 409
    # Reintento con otra clave y un medio aprobado
    pid2 = purchase(client, "fan-1", rid, token="tok_approve").json()["purchase_id"]
    process_payments()
    assert one(db, "SELECT status FROM purchases WHERE id = %s", pid2)["status"] == "CONFIRMED"
    assert one(db, "SELECT status FROM reservations WHERE id = %s", rid)["status"] == "CONFIRMED"


def test_declined_then_expired_frees_seats(client: httpx.Client, db: Any) -> None:
    match, rid = _hold(client, db)
    purchase(client, "fan-1", rid, token="tok_decline")
    process_payments()
    expire_reservation(db, rid)
    assert hold(client, "fan-2", match.id, [seat(number=1)]).status_code == 201


def test_approved_after_expiry_is_refunded(client: httpx.Client, db: Any) -> None:
    _, rid = _hold(client, db)
    pid = purchase(client, "fan-1", rid).json()["purchase_id"]
    expire_reservation(db, rid)
    # El ticker todavía no venció la compra: el consumidor cobra y encuentra la reserva vencida.
    from app.integrations.sqs import get_client  # noqa: F401 - asegura el cliente
    from app.services import outbox, payments
    from tests.support.flows import drain_queue

    outbox.relay_once(sleep=lambda _: None)
    for m in drain_queue():
        payments.process(m["Body"])
    p = one(db, "SELECT status, refund_status FROM purchases WHERE id = %s", pid)
    assert p["status"] == "EXPIRED"
    assert p["refund_status"] == "PENDING"
    assert count(db, "tickets") == 0
    process_payments()
    assert (
        one(db, "SELECT refund_status FROM purchases WHERE id = %s", pid)["refund_status"]
        == "REFUNDED"
    )
    assert payment_gateway.refunded(f"refund:{pid}")
