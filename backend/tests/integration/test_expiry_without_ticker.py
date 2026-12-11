"""SC-003: el vencimiento no depende del ticker (T093)."""

from __future__ import annotations

import time
from typing import Any

import httpx

from tests.support import auth
from tests.support.factories import create_match, seat
from tests.support.flows import hold, purchase
from tests.support.waiting_room import admit_fan


def test_expired_seats_available_immediately(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    admit_fan(match.id, "fan-2")
    db.execute(
        "UPDATE reservations SET created_at = now() - interval '300 seconds', expires_at = now()"
        " WHERE id = %s",
        (rid,),
    )
    db.execute("UPDATE seats SET hold_expires_at = now() WHERE reservation_id = %s", (rid,))
    started = time.monotonic()
    resp = hold(client, "fan-2", match.id, [seat()], admit=False)
    assert time.monotonic() - started < 1.0
    assert resp.status_code == 201
    h = {"Authorization": f"Bearer {auth.fan('fan-1')}"}
    assert client.get(f"/v1/reservations/{rid}", headers=h).json()["status"] == "EXPIRED"
    resp = purchase(client, "fan-1", rid)
    assert resp.status_code == 409
    assert resp.json()["type"] == "/problems/reservation-expired"
