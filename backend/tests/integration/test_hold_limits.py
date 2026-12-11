"""Límites de FR-006: una reserva activa y el tope de 4 entradas (T052)."""

from __future__ import annotations

from typing import Any

import httpx

from tests.support.factories import count, create_match, expire_reservation, give_tickets, seat
from tests.support.flows import hold


def test_second_active_reservation_is_409(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    first = hold(client, "fan-1", match.id, [seat(number=1)])
    resp = hold(client, "fan-1", match.id, [seat(number=2)])
    assert resp.status_code == 409
    body = resp.json()
    assert body["type"] == "/problems/active-reservation-exists"
    assert body["reservation_url"] == first.headers["Location"]


def test_three_tickets_plus_two_seats_is_409(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    give_tickets(db, match, "fan-1", 3)
    resp = hold(client, "fan-1", match.id, [seat(number=1), seat(number=2)])
    assert resp.status_code == 409
    body = resp.json()
    assert body["type"] == "/problems/ticket-limit-exceeded"
    assert body["limit"] == 4
    assert body["current"] == 3


def test_two_tickets_plus_two_seats_is_201(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    give_tickets(db, match, "fan-1", 2)
    assert hold(client, "fan-1", match.id, [seat(number=1), seat(number=2)]).status_code == 201


def test_own_expired_reservation_does_not_block(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    first = hold(client, "fan-1", match.id, [seat(number=1)])
    expire_reservation(db, first.json()["reservation_id"])
    # La reserva vencida terminó el turno (RESERVATION_EXPIRED): hold() vuelve a ingresar a la sala.
    resp = hold(client, "fan-1", match.id, [seat(number=1)])
    assert resp.status_code == 201
    assert count(db, "reservations", "status = 'EXPIRED' AND user_id = %s", "fan-1") == 1
