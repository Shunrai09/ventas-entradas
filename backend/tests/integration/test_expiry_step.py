"""Paso de vencimiento del ticker (T094)."""

from __future__ import annotations

from typing import Any

import httpx

from app.services import reservations
from tests.support.factories import count, create_match, expire_reservation, one, seat, seat_row
from tests.support.flows import hold, process_payments, purchase


def test_step_persists_expiry_and_frees_seats(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat(number=1), seat(number=2)]).json()["reservation_id"]
    expire_reservation(db, rid)
    first = reservations.expire_due()
    second = reservations.expire_due()
    assert first == {"reservations": 1, "seats": 2}
    assert second == {"reservations": 0, "seats": 0}
    r = one(db, "SELECT status, expired_at FROM reservations WHERE id = %s", rid)
    assert r["status"] == "EXPIRED" and r["expired_at"] is not None
    for n in (1, 2):
        s = seat_row(db, match.id, "Tribuna", "A", n)
        assert (s["status"], s["reservation_id"], s["hold_expires_at"]) == ("AVAILABLE", None, None)


def test_confirmed_never_expires(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    purchase(client, "fan-1", rid)
    process_payments()
    db.execute(
        "UPDATE reservations SET created_at = now() - interval '400 seconds',"
        " expires_at = now() - interval '100 seconds' WHERE id = %s",
        (rid,),
    )
    reservations.expire_due()
    assert one(db, "SELECT status FROM reservations WHERE id = %s", rid)["status"] == "CONFIRMED"
    assert seat_row(db, match.id, "Tribuna", "A", 1)["status"] == "SOLD"


def test_step_does_not_touch_reheld_seat(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat()]).json()["reservation_id"]
    expire_reservation(db, rid)
    rid2 = hold(client, "fan-2", match.id, [seat()]).json()["reservation_id"]
    reservations.expire_due()
    s = seat_row(db, match.id, "Tribuna", "A", 1)
    assert s["status"] == "HELD"
    assert str(s["reservation_id"]) == rid2
    assert count(db, "reservations", "status = 'EXPIRED'") == 1
