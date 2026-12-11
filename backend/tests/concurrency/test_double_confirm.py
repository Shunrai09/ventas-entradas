"""SC-002: confirmar dos veces da una sola compra y un solo cobro (T068)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.integrations import payment_gateway
from app.services import outbox
from tests.support import auth
from tests.support.concurrency import run_concurrently
from tests.support.factories import count, create_match, seat
from tests.support.flows import drain_queue, hold, process_payments, purchase, to_event

pytestmark = pytest.mark.concurrency


def _reservation(client: httpx.Client, db: Any) -> str:
    match = create_match(db)
    return str(
        hold(client, "fan-1", match.id, [seat(number=1), seat(number=2)]).json()["reservation_id"]
    )


def test_same_key_serial_and_parallel(client: httpx.Client, base_url: str, db: Any) -> None:
    rid = _reservation(client, db)
    serial = [purchase(client, "fan-1", rid, key="clave-compra-1") for _ in range(10)]
    assert {r.status_code for r in serial} == {202}
    assert len({r.text for r in serial}) == 1

    def call(c: httpx.Client, _i: int) -> httpx.Response:
        return c.post(
            f"/v1/reservations/{rid}/purchases",
            json={"payment_token": "tok_approve"},
            headers=auth.headers("fan-1", key="clave-compra-1"),
        )

    parallel = [r for r in run_concurrently(base_url, 10, call) if isinstance(r, httpx.Response)]
    assert len(parallel) == 10
    assert all(r.status_code == 202 and r.json() == serial[0].json() for r in parallel)
    assert count(db, "purchases") == 1


def test_two_tabs_different_keys(base_url: str, client: httpx.Client, db: Any) -> None:
    rid = _reservation(client, db)

    def call(c: httpx.Client, i: int) -> httpx.Response:
        return c.post(
            f"/v1/reservations/{rid}/purchases",
            json={"payment_token": "tok_approve"},
            headers=auth.headers("fan-1", key=f"pestana-{i}-clave"),
        )

    results = [r for r in run_concurrently(base_url, 2, call) if isinstance(r, httpx.Response)]
    codes = sorted(r.status_code for r in results)
    assert codes == [202, 409]
    conflict = next(r for r in results if r.status_code == 409).json()
    accepted = next(r for r in results if r.status_code == 202)
    assert conflict["type"] == "/problems/purchase-already-exists"
    assert conflict["purchase_url"] == accepted.headers["Location"]


def test_duplicates_charge_once(client: httpx.Client, db: Any) -> None:
    rid = _reservation(client, db)
    pid = purchase(client, "fan-1", rid).json()["purchase_id"]
    outbox.relay_once(sleep=lambda _: None)
    messages = drain_queue()
    # Reentregas: el mismo mensaje tres veces.
    from app.handlers.payments_consumer import handler

    for _ in range(3):
        for m in messages:
            handler(to_event([m]), None)
    process_payments()
    assert payment_gateway.approved_charges(pid) == 1
    assert count(db, "tickets") == 2
