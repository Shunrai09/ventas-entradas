"""Apartar: 300 s exactos, todo o nada y disponibilidad por tiempo (T051)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from tests.support.factories import (
    count,
    create_match,
    expire_reservation,
    one,
    seat,
    seat_row,
)
from tests.support.flows import hold


def test_expires_exactly_300_seconds_after_creation(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    resp = hold(client, "fan-1", match.id, [seat()])
    assert resp.status_code == 201
    row = one(
        db,
        "SELECT extract(epoch FROM expires_at - created_at) AS ttl, status FROM reservations "
        "WHERE id = %s",
        resp.json()["reservation_id"],
    )
    assert float(row["ttl"]) == 300.0
    assert row["status"] == "ACTIVE"
    s = seat_row(db, match.id, "Tribuna", "A", 1)
    assert s["status"] == "HELD"
    assert str(s["reservation_id"]) == resp.json()["reservation_id"]


def test_seat_held_by_other_is_409(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    assert hold(client, "fan-1", match.id, [seat()]).status_code == 201
    resp = hold(client, "fan-2", match.id, [seat()])
    assert resp.status_code == 409
    body = resp.json()
    assert body["type"] == "/problems/seat-unavailable"
    assert body["unavailable_seats"] == [seat()]


def test_all_or_nothing(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    assert hold(client, "fan-1", match.id, [seat(number=2)]).status_code == 201
    resp = hold(client, "fan-2", match.id, [seat(number=1), seat(number=2), seat(number=3)])
    assert resp.status_code == 409
    assert count(db, "reservations", "user_id = %s", "fan-2") == 0
    assert seat_row(db, match.id, "Tribuna", "A", 1)["status"] == "AVAILABLE"
    assert seat_row(db, match.id, "Tribuna", "A", 3)["status"] == "AVAILABLE"


def test_unknown_seats_are_404(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    other = create_match(db, {"Palco": ("900.00", 1, 5)})
    for seats, expected in [
        ([seat(number=999)], [seat(number=999)]),
        ([seat(zone="Inexistente")], [seat(zone="Inexistente")]),
        ([seat(zone="Palco", number=1)], [seat(zone="Palco", number=1)]),  # de otro partido
    ]:
        resp = hold(client, "fan-1", match.id, seats)
        assert resp.status_code == 404, resp.text
        assert resp.json()["unknown_seats"] == expected
    resp = hold(client, "fan-1", uuid.uuid4(), [seat()], admit=False)
    assert resp.status_code == 404
    assert other.id != match.id
    assert count(db, "reservations") == 0


def test_expired_hold_seat_can_be_taken(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    first = hold(client, "fan-1", match.id, [seat()])
    expire_reservation(db, first.json()["reservation_id"])
    second = hold(client, "fan-2", match.id, [seat()])
    assert second.status_code == 201
    s = seat_row(db, match.id, "Tribuna", "A", 1)
    assert str(s["reservation_id"]) == second.json()["reservation_id"]
