"""El acceso de la sala se exige al apartar (T104)."""

from __future__ import annotations

from typing import Any

import httpx

from app.services import waiting_room
from tests.support import auth
from tests.support.factories import count, create_match, expire_access, one, seat
from tests.support.flows import hold, process_payments, purchase
from tests.support.waiting_room import admit_fan


def _assert_403(resp: httpx.Response, state: str | None) -> dict[str, Any]:
    assert resp.status_code == 403, resp.text
    body: dict[str, Any] = resp.json()
    assert body["type"] == "/problems/waiting-room-access-required"
    assert body["turn_state"] == state
    return body


def test_hold_without_access_is_403(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=1)
    # Sin turno
    _assert_403(hold(client, "fan-0", match.id, [seat()], admit=False), None)
    # En espera
    client.post(f"/v1/matches/{match.id}/turns", headers=auth.headers("fan-1"))
    client.post(f"/v1/matches/{match.id}/turns", headers=auth.headers("fan-2"))
    waiting_room.run_admission_cycle(match.id)
    body = _assert_403(hold(client, "fan-2", match.id, [seat()], admit=False), "WAITING")
    assert body["position"] == 1 and body["turn_url"]
    # Acceso vencido, sin ticker
    turn_id = one(db, "SELECT id FROM turns WHERE user_id = 'fan-1'")["id"]
    expire_access(db, turn_id)
    _assert_403(hold(client, "fan-1", match.id, [seat()], admit=False), "ENDED")
    assert count(db, "reservations") == 0
    assert count(db, "seats", "status <> 'AVAILABLE'") == 0


def test_ended_turn_after_purchase_or_expiry_is_403(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    rid = hold(client, "fan-1", match.id, [seat(number=1)]).json()["reservation_id"]
    purchase(client, "fan-1", rid)
    process_payments()
    _assert_403(hold(client, "fan-1", match.id, [seat(number=2)], admit=False), "ENDED")


def test_active_reservation_with_and_without_access(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    first = hold(client, "fan-1", match.id, [seat(number=1)])
    rid = first.json()["reservation_id"]
    again = hold(client, "fan-1", match.id, [seat(number=2)], admit=False)
    assert again.status_code == 409
    assert again.json()["type"] == "/problems/active-reservation-exists"
    turn_id = one(db, "SELECT id FROM turns WHERE user_id = 'fan-1'")["id"]
    expire_access(db, turn_id)
    body = _assert_403(hold(client, "fan-1", match.id, [seat(number=2)], admit=False), "ADMITTED")
    assert body["reservation_url"] == f"/v1/reservations/{rid}"
    assert count(db, "reservations") == 1


def test_rejected_hold_keeps_turn_and_retry_works(client: httpx.Client, db: Any) -> None:
    match = create_match(db)
    hold(client, "fan-2", match.id, [seat(number=1)])
    admit_fan(match.id, "fan-1")
    assert hold(client, "fan-1", match.id, [seat(number=1)], admit=False).status_code == 409
    assert hold(client, "fan-1", match.id, [seat(number=2)], admit=False).status_code == 201


def test_access_expiry_after_hold_does_not_change_reservation(
    client: httpx.Client, db: Any
) -> None:
    match = create_match(db)
    resp = hold(client, "fan-1", match.id, [seat()])
    rid = resp.json()["reservation_id"]
    before = one(db, "SELECT status, expires_at FROM reservations WHERE id = %s", rid)
    turn_id = one(db, "SELECT id FROM turns WHERE user_id = 'fan-1'")["id"]
    expire_access(db, turn_id)
    waiting_room.run_admission_cycle(match.id)
    after = one(db, "SELECT status, expires_at FROM reservations WHERE id = %s", rid)
    assert before == after
    assert purchase(client, "fan-1", rid).status_code == 202
