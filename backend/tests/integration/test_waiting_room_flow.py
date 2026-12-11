"""Flujo de la sala de espera (T102)."""

from __future__ import annotations

from typing import Any

import httpx

from app.services import waiting_room
from tests.support import auth
from tests.support.factories import count, create_match, expire_reservation, give_tickets, seat
from tests.support.flows import hold, process_payments, purchase


def _join(client: httpx.Client, match_id: Any, sub: str) -> httpx.Response:
    return client.post(f"/v1/matches/{match_id}/turns", headers=auth.headers(sub))


def _state(client: httpx.Client, location: str, sub: str) -> dict[str, Any]:
    resp = client.get(location, headers={"Authorization": f"Bearer {auth.fan(sub)}"})
    data: dict[str, Any] = resp.json()
    return data


def test_independent_scenario_capacity_2(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=2)
    loc = {sub: _join(client, match.id, sub).headers["Location"] for sub in ("a", "b", "c")}
    waiting_room.run_admission_cycle(match.id)
    assert _state(client, loc["a"], "a")["state"] == "ADMITTED"
    assert _state(client, loc["b"], "b")["state"] == "ADMITTED"
    third = _state(client, loc["c"], "c")
    assert (third["state"], third["position"]) == ("WAITING", 1)
    assert hold(client, "c", match.id, [seat(number=3)], admit=False).status_code == 403
    # Termina un turno: "a" compra.
    rid = hold(client, "a", match.id, [seat(number=1)], admit=False).json()["reservation_id"]
    purchase(client, "a", rid)
    process_payments()
    waiting_room.run_admission_cycle(match.id)
    assert _state(client, loc["a"], "a")["ended_reason"] == "PURCHASED"
    assert _state(client, loc["c"], "c")["state"] == "ADMITTED"
    assert hold(client, "c", match.id, [seat(number=3)], admit=False).status_code == 201


def test_arrival_order_and_position_never_increases(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=3)
    subs = [f"fan-{i}" for i in range(10)]
    locs = [_join(client, match.id, s).headers["Location"] for s in subs]
    admitted_order: list[str] = []
    last_positions: dict[str, int] = {}
    for _ in range(5):
        waiting_room.run_admission_cycle(match.id)
        for sub, loc in zip(subs, locs, strict=True):
            st = _state(client, loc, sub)
            if st["state"] == "WAITING":
                assert st["position"] <= last_positions.get(sub, 10**9)
                last_positions[sub] = st["position"]
            elif st["state"] == "ADMITTED" and sub not in admitted_order:
                admitted_order.append(sub)
        # Liberar los lugares: vencen los accesos de los admitidos.
        db.execute(
            "UPDATE turns SET admitted_at = now() - interval '200 seconds',"
            " access_expires_at = now() - interval '1 second' WHERE state = 'ADMITTED'"
        )
    assert admitted_order == subs


def test_turn_ends_on_reservation_expiry_not_on_decline(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=5)
    loc = _join(client, match.id, "fan-1").headers["Location"]
    waiting_room.run_admission_cycle(match.id)
    rid = hold(client, "fan-1", match.id, [seat()], admit=False).json()["reservation_id"]
    purchase(client, "fan-1", rid, token="tok_decline")
    process_payments()
    waiting_room.run_admission_cycle(match.id)
    assert _state(client, loc, "fan-1")["state"] == "ADMITTED"
    expire_reservation(db, rid)
    st = _state(client, loc, "fan-1")
    assert (st["state"], st["ended_reason"]) == ("ENDED", "RESERVATION_EXPIRED")


def test_rejoin_after_end_gets_higher_number(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=5)
    first = _join(client, match.id, "fan-1").json()
    waiting_room.run_admission_cycle(match.id)
    db.execute(
        "UPDATE turns SET admitted_at = now() - interval '200 seconds',"
        " access_expires_at = now() - interval '1 second'"
    )
    again = _join(client, match.id, "fan-1")
    assert again.status_code == 201
    assert again.json()["queue_number"] > first["queue_number"]
    assert again.json()["turn_id"] != first["turn_id"]


def test_permissions_and_limits(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=5)
    admin = client.post(f"/v1/matches/{match.id}/turns", headers=auth.headers("adm", role="admin"))
    assert admin.status_code == 403
    give_tickets(db, match, "fan-4", 4)
    full = _join(client, match.id, "fan-4")
    assert full.status_code == 409
    assert full.json()["type"] == "/problems/ticket-limit-reached"
    assert (full.json()["limit"], full.json()["current"]) == (4, 4)
    loc = _join(client, match.id, "fan-1").headers["Location"]
    other = client.get(loc, headers={"Authorization": f"Bearer {auth.fan('fan-2')}"})
    assert other.status_code == 403


def test_admin_summary_counts(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=2)
    for sub in ("a", "b", "c", "d"):
        _join(client, match.id, sub)
    waiting_room.run_admission_cycle(match.id)
    summary = client.get(
        f"/v1/matches/{match.id}/turns", headers={"Authorization": f"Bearer {auth.admin()}"}
    ).json()["summary"]
    assert (summary["waiting_count"], summary["admitted_count"]) == (2, 2)


def test_join_does_not_touch_seats(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=5)
    before = count(db, "seats", "status = 'AVAILABLE'")
    _join(client, match.id, "fan-1")
    waiting_room.run_admission_cycle(match.id)
    assert count(db, "seats", "status = 'AVAILABLE'") == before
    assert count(db, "reservations") == 0
