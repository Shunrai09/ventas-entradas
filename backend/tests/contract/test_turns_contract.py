"""Contrato de la sala de espera (T101)."""

from __future__ import annotations

from typing import Any

import httpx

from app.services import waiting_room
from tests.support import auth
from tests.support.factories import create_match, seat
from tests.support.flows import hold


def _join(client: httpx.Client, match_id: Any, sub: str, key: str | None = None) -> httpx.Response:
    return client.post(f"/v1/matches/{match_id}/turns", headers=auth.headers(sub, key=key))


def test_join_201_then_200(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=10)
    first = _join(client, match.id, "fan-1")
    assert first.status_code == 201
    body = first.json()
    assert set(body) == {"turn_id", "match_id", "queue_number", "joined_at"}
    assert first.headers["Location"] == f"/v1/matches/{match.id}/turns/{body['turn_id']}"
    assert first.headers["Retry-After"] == "3"
    again = _join(client, match.id, "fan-1")
    assert again.status_code == 200
    assert again.json()["turn_id"] == body["turn_id"]


def test_turn_status_fields(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=10)
    location = _join(client, match.id, "fan-1").headers["Location"]
    h = {"Authorization": f"Bearer {auth.fan('fan-1')}"}
    waiting = client.get(location, headers=h)
    assert waiting.status_code == 200
    assert set(waiting.json()) == {
        "turn_id",
        "match_id",
        "queue_number",
        "joined_at",
        "state",
        "position",
        "access_expires_at",
        "reservation_url",
        "ended_reason",
        "retry_after_seconds",
        "server_time",
    }
    assert waiting.json()["state"] == "WAITING"
    assert waiting.headers["Retry-After"] == "3"
    waiting_room.run_admission_cycle(match.id)
    admitted = client.get(location, headers=h)
    assert admitted.json()["state"] == "ADMITTED"
    assert admitted.json()["access_expires_at"] is not None
    assert "Retry-After" not in admitted.headers


def test_admin_listing(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=1)
    for sub in ("fan-1", "fan-2", "fan-3"):
        _join(client, match.id, sub)
    waiting_room.run_admission_cycle(match.id)
    resp = client.get(
        f"/v1/matches/{match.id}/turns", headers={"Authorization": f"Bearer {auth.admin()}"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["summary"] == {
        "capacity": 1,
        "waiting_count": 2,
        "admitted_count": 1,
        "admitted_watermark": 1,
    }
    assert [i["user_id"] for i in body["items"]] == ["fan-1", "fan-2", "fan-3"]
    filtered = client.get(
        f"/v1/matches/{match.id}/turns?state=WAITING",
        headers={"Authorization": f"Bearer {auth.admin()}"},
    ).json()
    assert [i["user_id"] for i in filtered["items"]] == ["fan-2", "fan-3"]


def test_access_required_problem(client: httpx.Client, db: Any) -> None:
    match = create_match(db, room_capacity=1)
    _join(client, match.id, "fan-1")
    location = _join(client, match.id, "fan-2").headers["Location"]
    waiting_room.run_admission_cycle(match.id)
    resp = hold(client, "fan-2", match.id, [seat()], admit=False)
    assert resp.status_code == 403
    body = resp.json()
    assert body["type"] == "/problems/waiting-room-access-required"
    assert body["turn_state"] == "WAITING"
    assert body["position"] == 1
    assert body["turn_url"] == location
